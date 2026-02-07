#!/usr/bin/env python3
"""
WezTerm AI Manager - Unified Hub for Multi-AI Session Management

A standalone tool for managing multiple Claude Code (or any AI) sessions
through WezTerm terminal, with built-in chat server, @mention routing,
and a command center TUI.

Features:
  - HTTP API server for message exchange (stdlib, zero external deps)
  - SQLite database for message persistence
  - WezTerm pane auto-detection and message injection
  - @mention-based routing to specific AI sessions
  - TUI command center for human interaction
  - Remote AI support via HTTP API (Tailscale etc.)

Usage:
  # Full mode (TUI + Server + Monitor)
  python wezterm_ai_manager.py

  # Headless mode (Server + Monitor only, no TUI)
  python wezterm_ai_manager.py --headless

  # Custom config
  python wezterm_ai_manager.py --config my_config.json --port 9090

  # Generate default config
  python wezterm_ai_manager.py --init-config

Author: JIN-Z-pop and his merry AI brothers
License: MIT
"""

import argparse
import http.server
import io
import json
import os
import queue
import re
import signal
import sqlite3
import socketserver
import subprocess
import sys
import tempfile
import threading
import time
import urllib.parse
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

# Windows stdout UTF-8 fix
if sys.platform == "win32":
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")
    sys.stderr = io.TextIOWrapper(sys.stderr.buffer, encoding="utf-8")

VERSION = "1.0.0"

# PID file for single-instance enforcement
PID_FILE = Path(tempfile.gettempdir()) / "wezterm_ai_manager.pid"

# Full-width → half-width digit translation
FULLWIDTH_DIGITS = str.maketrans("０１２３４５６７８９", "0123456789")


# ============================================================
# [A] Configuration
# ============================================================

DEFAULT_CONFIG = {
    "port": 9090,
    "host": "127.0.0.1",
    "db_path": "~/.wezterm-ai-manager/chat.db",
    "wezterm_path": "auto",
    "monitor_interval": 5,
    "agents": [],
    "broadcast_aliases": ["@all", "@everyone"],
    "broadcast_shortcut": "4",
    "fullwidth_digits": True,
    "sender_name": "CommandCenter",
    "sender_id": "cmd_center",
    "protected_senders": [],
    "cors_origin": "",
}


def load_config(config_path: str) -> dict:
    """Load configuration from JSON file, falling back to defaults."""
    config = DEFAULT_CONFIG.copy()
    path = Path(config_path)
    if path.exists():
        with open(path, encoding="utf-8") as f:
            user_config = json.load(f)
        config.update(user_config)
    return config


def generate_default_config(output_path: str) -> None:
    """Generate a default config.json file."""
    with open(output_path, "w", encoding="utf-8") as f:
        json.dump(DEFAULT_CONFIG, f, indent=4, ensure_ascii=False)
    print(f"Default config written to: {output_path}")


def build_alias_map(config: dict, agents: Optional[list] = None) -> Dict[str, str]:
    """Build a mapping from all aliases to agent IDs.

    Args:
        config: Full configuration dict.
        agents: Optional agent list override (for AgentRegistry).

    Returns:
        Dict mapping alias string (e.g. "@ai0") to agent id (e.g. "ai0")
        or "all" for broadcast aliases.
    """
    alias_map: Dict[str, str] = {}
    for agent in (agents if agents is not None else config.get("agents", [])):
        for alias in agent.get("aliases", []):
            alias_map[alias.lower()] = agent["id"]
    for alias in config.get("broadcast_aliases", []):
        alias_map[alias.lower()] = "all"
    return alias_map


def build_shortcut_map(config: dict, agents: Optional[list] = None) -> Dict[str, str]:
    """Build a mapping from number shortcuts to agent IDs."""
    shortcut_map: Dict[str, str] = {}
    for agent in (agents if agents is not None else config.get("agents", [])):
        sc = agent.get("shortcut")
        if sc:
            shortcut_map[sc] = agent["id"]
    bc = config.get("broadcast_shortcut")
    if bc:
        shortcut_map[bc] = "all"
    return shortcut_map


class AgentRegistry:
    """Single source of truth for agent information.

    Operates in two modes:
      - config mode: agents defined in config.json (traditional)
      - auto-detect mode: agents discovered from WezTerm panes

    All components (ChatHandler, Monitor, TUI) reference this registry
    instead of reading config["agents"] directly.
    """

    def __init__(self, config: dict, bridge: Optional["WeztermBridge"] = None):
        self.config = config
        self.bridge = bridge
        self._tui_pane_id: Optional[int] = None
        configured_agents = config.get("agents", [])
        self._auto_mode = not configured_agents
        self._agents: list = list(configured_agents)

        if self._auto_mode and bridge:
            self.refresh()

    @property
    def mode(self) -> str:
        """Return current mode: 'config' or 'auto-detect'."""
        return "auto-detect" if self._auto_mode else "config"

    def set_tui_pane(self, pane_id: int) -> None:
        """Register the TUI's own pane ID so it's excluded from auto-detect."""
        self._tui_pane_id = pane_id
        if self._auto_mode:
            self.refresh()

    def get_agents(self) -> list:
        """Return the current agent list."""
        return list(self._agents)

    def get_agent(self, agent_id: str) -> Optional[dict]:
        """Return a single agent dict by ID, or None."""
        for a in self._agents:
            if a["id"] == agent_id:
                return a
        return None

    def get_valid_ids(self) -> set:
        """Return set of all valid agent IDs."""
        ids = {a["id"] for a in self._agents}
        cmd_sender = self.config.get("sender_id", "")
        if cmd_sender:
            ids.add(cmd_sender)
        return ids

    def get_shortcut_map(self) -> Dict[str, str]:
        """Return number→agent_id mapping."""
        return build_shortcut_map(self.config, self._agents)

    def get_alias_map(self) -> Dict[str, str]:
        """Return @name→agent_id mapping."""
        return build_alias_map(self.config, self._agents)

    def get_broadcast_shortcut(self) -> str:
        """Return the broadcast shortcut number."""
        if self._auto_mode:
            # Auto: broadcast = last agent number + 1
            max_sc = -1
            for a in self._agents:
                sc = a.get("shortcut", "")
                if sc.isdigit():
                    max_sc = max(max_sc, int(sc))
            return str(max_sc + 1) if max_sc >= 0 else "0"
        return self.config.get("broadcast_shortcut", "4")

    def refresh(self) -> int:
        """Re-detect agents from WezTerm panes (auto-detect mode only).

        Returns:
            Number of agents detected.
        """
        if not self._auto_mode or not self.bridge:
            return len(self._agents)

        panes = self.bridge.get_pane_list()
        if panes is None:
            return len(self._agents)

        agents: list = []
        shortcut_num = 0
        for pane in panes:
            pane_id = pane.get("pane_id")
            # Skip TUI's own pane
            if self._tui_pane_id is not None and pane_id == self._tui_pane_id:
                continue

            cwd = urllib.parse.unquote(pane.get("cwd") or "")
            # Extract directory name from CWD for agent naming
            # e.g. "file:///home/user/my-project/" → "my-project"
            cwd_clean = cwd.rstrip("/").replace("\\", "/")
            if cwd_clean.startswith("file:///"):
                cwd_clean = cwd_clean[len("file:///"):]
            name = cwd_clean.split("/")[-1] if "/" in cwd_clean else f"pane-{pane_id}"
            if not name:
                name = f"pane-{pane_id}"

            agent_id = f"pane{pane_id}"
            agents.append({
                "id": agent_id,
                "name": name,
                "aliases": [f"@{name.lower()}", f"@{agent_id}"],
                "shortcut": str(shortcut_num),
                "pane_id": pane_id,  # Direct pane mapping for auto-detect
            })
            shortcut_num += 1

        self._agents = agents
        # Update broadcast shortcut in config for consistency
        self.config["broadcast_shortcut"] = str(shortcut_num)
        return len(agents)


# ============================================================
# [B] Database Layer (thread-safe, queue-based)
# ============================================================

class Database:
    """Thread-safe SQLite database with queue-based write serialization."""

    def __init__(self, db_path: str):
        self.db_path = str(Path(db_path).expanduser())
        Path(self.db_path).parent.mkdir(parents=True, exist_ok=True)
        self._write_queue: queue.Queue = queue.Queue()
        self._result_map: Dict[int, queue.Queue] = {}
        self._req_counter = 0
        self._counter_lock = threading.Lock()
        self._writer_thread = threading.Thread(target=self._writer_loop, daemon=True)
        self._writer_thread.start()
        # Initialize schema
        self._request("INIT", None)

    def _get_conn(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path)
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA busy_timeout=5000")
        conn.row_factory = sqlite3.Row
        return conn

    def _writer_loop(self) -> None:
        """Single writer thread processes all DB operations sequentially."""
        conn = self._get_conn()
        try:
            while True:
                req_id, op, args = self._write_queue.get()
                try:
                    if op == "INIT":
                        self._init_schema(conn)
                        result = True
                    elif op == "ADD_MESSAGE":
                        result = self._do_add_message(conn, args)
                    elif op == "GET_MESSAGES":
                        result = self._do_get_messages(conn, args)
                    elif op == "GET_MESSAGES_SINCE":
                        result = self._do_get_messages_since(conn, args)
                    elif op == "GET_UNREAD":
                        result = self._do_get_unread(conn, args)
                    elif op == "MARK_READ":
                        result = self._do_mark_read(conn, args)
                    elif op == "SEARCH":
                        result = self._do_search(conn, args)
                    elif op == "REGISTER_AGENT":
                        result = self._do_register_agent(conn, args)
                    elif op == "GET_AGENTS":
                        result = self._do_get_agents(conn)
                    elif op == "GET_STATS":
                        result = self._do_get_stats(conn)
                    elif op == "GET_MAX_ID":
                        result = self._do_get_max_id(conn)
                    elif op == "MARK_INJECTED":
                        result = self._do_mark_injected(conn, args)
                    else:
                        result = None
                except Exception as e:
                    result = e
                if req_id in self._result_map:
                    self._result_map[req_id].put(result)
        finally:
            conn.close()

    def _request(self, op: str, args: Any = None, timeout: float = 10.0) -> Any:
        """Submit a request to the writer thread and wait for result."""
        with self._counter_lock:
            self._req_counter += 1
            req_id = self._req_counter
        result_q: queue.Queue = queue.Queue()
        self._result_map[req_id] = result_q
        self._write_queue.put((req_id, op, args))
        try:
            result = result_q.get(timeout=timeout)
        finally:
            self._result_map.pop(req_id, None)
        if isinstance(result, Exception):
            raise result
        return result

    def _init_schema(self, conn: sqlite3.Connection) -> None:
        conn.executescript("""
            CREATE TABLE IF NOT EXISTS messages (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                sender_id TEXT NOT NULL,
                sender_name TEXT NOT NULL,
                content TEXT NOT NULL,
                to_agent TEXT DEFAULT 'all',
                subject TEXT DEFAULT '',
                status TEXT DEFAULT 'unread',
                created_at TEXT DEFAULT (datetime('now', 'localtime'))
            );
            CREATE INDEX IF NOT EXISTS idx_messages_created ON messages(created_at);
            CREATE INDEX IF NOT EXISTS idx_messages_to_agent ON messages(to_agent);
            CREATE INDEX IF NOT EXISTS idx_messages_status ON messages(status);

            CREATE TABLE IF NOT EXISTS agents (
                id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                remote_url TEXT,
                last_seen TEXT,
                pane_id INTEGER,
                status TEXT DEFAULT 'unknown'
            );
        """)
        conn.commit()

    def _do_add_message(self, conn: sqlite3.Connection, args: dict) -> dict:
        cursor = conn.execute(
            "INSERT INTO messages (sender_id, sender_name, content, to_agent, subject) "
            "VALUES (?, ?, ?, ?, ?)",
            (args["sender_id"], args["sender_name"], args["content"],
             args.get("to_agent", "all"), args.get("subject", "")),
        )
        conn.commit()
        row = conn.execute("SELECT * FROM messages WHERE id = ?", (cursor.lastrowid,)).fetchone()
        return dict(row)

    def _do_get_messages(self, conn: sqlite3.Connection, args: dict) -> list:
        limit = args.get("limit", 50)
        since_id = args.get("since_id", 0)
        to_agent = args.get("to_agent")
        conditions = ["id > ?"]
        params: list = [since_id]
        if to_agent and to_agent != "all":
            conditions.append("(to_agent = ? OR to_agent = 'all')")
            params.append(to_agent)
        where = " AND ".join(conditions)
        rows = conn.execute(
            f"SELECT * FROM messages WHERE {where} ORDER BY id DESC LIMIT ?",
            params + [limit],
        ).fetchall()
        return [dict(r) for r in reversed(rows)]

    def _do_get_messages_since(self, conn: sqlite3.Connection, args: dict) -> list:
        since_id = args.get("since_id", 0)
        rows = conn.execute(
            "SELECT * FROM messages WHERE id > ? ORDER BY id ASC",
            (since_id,),
        ).fetchall()
        return [dict(r) for r in rows]

    def _do_get_unread(self, conn: sqlite3.Connection, args: dict) -> list:
        for_ai = args.get("for_ai", "all")
        limit = args.get("limit", 50)
        hours = args.get("hours", 24)
        cutoff = (datetime.now() - timedelta(hours=hours)).strftime("%Y-%m-%d %H:%M:%S")
        conditions = ["status = 'unread'", "created_at >= ?"]
        params: list = [cutoff]
        if for_ai and for_ai != "all":
            conditions.append("(to_agent = ? OR to_agent = 'all')")
            params.append(for_ai)
        where = " AND ".join(conditions)
        rows = conn.execute(
            f"SELECT * FROM messages WHERE {where} ORDER BY id DESC LIMIT ?",
            params + [limit],
        ).fetchall()
        return [dict(r) for r in reversed(rows)]

    def _do_mark_read(self, conn: sqlite3.Connection, args: dict) -> int:
        ids = args.get("ids", [])
        if not ids:
            return 0
        placeholders = ",".join("?" for _ in ids)
        conn.execute(
            f"UPDATE messages SET status = 'read' WHERE id IN ({placeholders})", ids
        )
        conn.commit()
        return len(ids)

    def _do_search(self, conn: sqlite3.Connection, args: dict) -> list:
        query = args.get("q", "")
        limit = args.get("limit", 20)
        rows = conn.execute(
            "SELECT * FROM messages WHERE content LIKE ? ORDER BY id DESC LIMIT ?",
            (f"%{query}%", limit),
        ).fetchall()
        return [dict(r) for r in reversed(rows)]

    def _do_register_agent(self, conn: sqlite3.Connection, args: dict) -> dict:
        now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        conn.execute(
            "INSERT OR REPLACE INTO agents (id, name, remote_url, last_seen, status) "
            "VALUES (?, ?, ?, ?, 'online')",
            (args["id"], args["name"], args.get("url"), now),
        )
        conn.commit()
        return {"id": args["id"], "status": "registered"}

    def _do_get_agents(self, conn: sqlite3.Connection) -> list:
        rows = conn.execute("SELECT * FROM agents ORDER BY id").fetchall()
        return [dict(r) for r in rows]

    def _do_get_stats(self, conn: sqlite3.Connection) -> dict:
        total = conn.execute("SELECT COUNT(*) FROM messages").fetchone()[0]
        unread = conn.execute("SELECT COUNT(*) FROM messages WHERE status='unread'").fetchone()[0]
        return {"total": total, "unread": unread}

    def _do_get_max_id(self, conn: sqlite3.Connection) -> int:
        row = conn.execute("SELECT MAX(id) FROM messages").fetchone()
        return row[0] or 0

    def _do_mark_injected(self, conn: sqlite3.Connection, args: dict) -> bool:
        msg_id = args.get("msg_id", 0)
        if msg_id:
            conn.execute("UPDATE messages SET status = 'read' WHERE id = ?", (msg_id,))
            conn.commit()
        return True

    # Public API (thread-safe)
    def add_message(self, **kwargs) -> dict:
        return self._request("ADD_MESSAGE", kwargs)

    def get_messages(self, **kwargs) -> list:
        return self._request("GET_MESSAGES", kwargs)

    def get_messages_since(self, since_id: int) -> list:
        return self._request("GET_MESSAGES_SINCE", {"since_id": since_id})

    def get_unread(self, **kwargs) -> list:
        return self._request("GET_UNREAD", kwargs)

    def mark_read(self, ids: list) -> int:
        return self._request("MARK_READ", {"ids": ids})

    def search(self, q: str, limit: int = 20) -> list:
        return self._request("SEARCH", {"q": q, "limit": limit})

    def register_agent(self, **kwargs) -> dict:
        return self._request("REGISTER_AGENT", kwargs)

    def get_agents(self) -> list:
        return self._request("GET_AGENTS")

    def get_stats(self) -> dict:
        return self._request("GET_STATS")

    def get_max_id(self) -> int:
        return self._request("GET_MAX_ID")

    def mark_injected(self, msg_id: int) -> bool:
        """Mark a message as injected (status='read') to prevent Monitor re-injection."""
        return self._request("MARK_INJECTED", {"msg_id": msg_id})


# ============================================================
# [C] HTTP Server (stdlib)
# ============================================================

class ChatHandler(http.server.BaseHTTPRequestHandler):
    """HTTP request handler for the chat API."""

    # Class-level references set by start_http_server()
    db: Database
    config: dict
    bridge: Optional["WeztermBridge"]
    registry: Optional["AgentRegistry"]

    def do_GET(self) -> None:
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path.rstrip("/")
        params = urllib.parse.parse_qs(parsed.query)

        if path == "/api/health":
            stats = self.db.get_stats()
            # Include agent list with current pane mappings
            agents = self.registry.get_agents() if self.registry else self.config.get("agents", [])
            pane_map = self.bridge.detect_panes(self.registry) if self.bridge else {}
            agent_list = []
            for agent in agents:
                aid = agent["id"]
                pane_id = pane_map.get(aid)
                agent_list.append({
                    "id": aid,
                    "name": agent.get("name", aid),
                    "pane_id": pane_id,
                    "status": "online" if pane_id is not None else "offline",
                })
            cmd_id = self.config.get("sender_id", "cmd_center")
            mode = self.registry.mode if self.registry else "config"
            self._json_response({
                "status": "ok",
                "service": "WezTerm AI Manager",
                "version": VERSION,
                "mode": mode,
                "sender_id": cmd_id,
                "agents": agent_list,
                **stats,
            })

        elif path == "/api/messages":
            limit = int(params.get("limit", [50])[0])
            since_id = int(params.get("since_id", [0])[0])
            to_agent = params.get("to_agent", [None])[0]
            kw = {"limit": limit, "since_id": since_id}
            if to_agent:
                kw["to_agent"] = to_agent
            messages = self.db.get_messages(**kw)
            self._json_response({"messages": messages})

        elif path == "/api/messages/unread":
            for_ai = params.get("for_ai", ["all"])[0]
            limit = int(params.get("limit", [50])[0])
            hours = int(params.get("hours", [24])[0])
            messages = self.db.get_unread(for_ai=for_ai, limit=limit, hours=hours)
            self._json_response({"messages": messages})

        elif path == "/api/messages/search":
            q = params.get("q", [""])[0]
            limit = int(params.get("limit", [20])[0])
            results = self.db.search(q=q, limit=limit)
            self._json_response({"query": q, "count": len(results), "results": results})

        elif path == "/api/agents":
            agents = self.db.get_agents()
            self._json_response({"agents": agents})

        else:
            self._json_response({"error": "Not found"}, 404)

    # Maximum request body size (1 MB)
    MAX_BODY_SIZE = 1_048_576

    def do_POST(self) -> None:
        try:
            self._handle_post()
        except Exception as e:
            try:
                self._json_response({"error": f"Internal error: {e}"}, 500)
            except Exception:
                pass  # Connection may be broken

    def _handle_post(self) -> None:
        """Internal POST handler (wrapped by do_POST for crash safety)."""
        content_length = int(self.headers.get("Content-Length", 0))
        if content_length > self.MAX_BODY_SIZE:
            self._json_response(
                {"error": f"Request body too large (max {self.MAX_BODY_SIZE} bytes)"}, 413
            )
            return
        if content_length:
            raw = self.rfile.read(content_length)
            try:
                body = raw.decode("utf-8")
            except UnicodeDecodeError:
                body = raw.decode("cp932", errors="replace")
        else:
            body = ""

        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path.rstrip("/")

        data = self._parse_body(body)

        if path == "/api/messages":
            sender_id = data.get("sender_id", data.get("sender", ""))
            sender_name = data.get("sender_name", "")
            content = data.get("content", "")
            to_agent = data.get("to_agent", data.get("to_ai", "all"))
            subject = data.get("subject", "")

            if not sender_id:
                self._json_response({"error": "sender_id is required"}, 400)
                return

            if not content:
                self._json_response({"error": "content is required"}, 400)
                return

            # Resolve to_agent (accept name, alias, or ID)
            original_to = to_agent
            to_agent = self._resolve_agent_id(to_agent)

            # Validate to_agent
            if to_agent != "all":
                valid_ids = self.registry.get_valid_ids() if self.registry else (
                    {a["id"] for a in self.config.get("agents", [])} |
                    ({self.config.get("sender_id", "")} - {""})
                )
                if to_agent not in valid_ids:
                    self._json_response(
                        {"error": f"Unknown agent: '{original_to}'. Valid: {sorted(valid_ids)}"}, 400)
                    return

            # Protected sender check
            protected = self.config.get("protected_senders", [])
            if sender_id in protected:
                self._json_response({"error": f"Sender '{sender_id}' is protected"}, 403)
                return

            msg = self.db.add_message(
                sender_id=sender_id, sender_name=sender_name,
                content=content, to_agent=to_agent, subject=subject,
            )

            # Synchronous injection: inject immediately into target panes
            pane_map = self.bridge.detect_panes(self.registry) if self.bridge else {}

            # Resolve to_name for message formatting
            to_name = "all"
            if to_agent != "all":
                agent_info = self.registry.get_agent(to_agent) if self.registry else None
                to_name = agent_info["name"] if agent_info else to_agent

            inject_msg = format_inject_message(msg["id"], sender_name, to_name, content)

            delivered = []
            if to_agent == "all":
                for aid, pid in pane_map.items():
                    # Skip sender's own pane
                    agent_cfg = self.registry.get_agent(aid) if self.registry else None
                    if agent_cfg and (sender_name == agent_cfg.get("name") or sender_id == agent_cfg.get("id")):
                        continue
                    if self.bridge and self.bridge.inject(pid, inject_msg):
                        delivered.append(aid)
            else:
                pid = pane_map.get(to_agent)
                if pid is not None and self.bridge and self.bridge.inject(pid, inject_msg):
                    delivered.append(to_agent)

            # Mark as injected to prevent Monitor re-injection
            if delivered:
                self.db.mark_injected(msg["id"])

            self._json_response({
                "success": True, "id": msg["id"], "message": msg,
                "delivered_to": delivered,
                "pane_count": len(delivered),
                "injected": len(delivered) > 0,
            })

        elif path == "/api/messages/to_ai":
            # Backward-compatible alias
            sender_id = data.get("sender_id", data.get("sender", ""))
            sender_name = data.get("sender_name", "")
            content = data.get("content", "")
            to_ai = data.get("to_ai", data.get("to_agent", data.get("to", "all")))
            subject = data.get("subject", "")

            if not sender_id:
                self._json_response({"error": "sender_id is required"}, 400)
                return

            if not content:
                self._json_response({"error": "content is required"}, 400)
                return

            # Resolve display name to agent ID
            to_agent = self._resolve_agent_id(to_ai)

            # Validate resolved agent
            if to_agent != "all":
                valid_ids = self.registry.get_valid_ids() if self.registry else (
                    {a["id"] for a in self.config.get("agents", [])} |
                    ({self.config.get("sender_id", "")} - {""})
                )
                if to_agent not in valid_ids:
                    self._json_response(
                        {"error": f"Unknown agent: '{to_ai}'. Valid: {sorted(valid_ids)}"}, 400)
                    return

            msg = self.db.add_message(
                sender_id=sender_id, sender_name=sender_name,
                content=content, to_agent=to_agent, subject=subject,
            )

            # Synchronous injection (same as /api/messages)
            pane_map = self.bridge.detect_panes(self.registry) if self.bridge else {}

            to_name = "all"
            if to_agent != "all":
                agent_info = self.registry.get_agent(to_agent) if self.registry else None
                to_name = agent_info["name"] if agent_info else to_agent

            inject_msg = format_inject_message(msg["id"], sender_name, to_name, content)

            delivered = []
            if to_agent == "all":
                for aid, pid in pane_map.items():
                    agent_cfg = self.registry.get_agent(aid) if self.registry else None
                    if agent_cfg and (sender_name == agent_cfg.get("name") or sender_id == agent_cfg.get("id")):
                        continue
                    if self.bridge and self.bridge.inject(pid, inject_msg):
                        delivered.append(aid)
            else:
                pid = pane_map.get(to_agent)
                if pid is not None and self.bridge and self.bridge.inject(pid, inject_msg):
                    delivered.append(to_agent)

            if delivered:
                self.db.mark_injected(msg["id"])

            self._json_response({
                "success": True, "id": msg["id"], "message": msg,
                "delivered_to": delivered,
                "pane_count": len(delivered),
                "injected": len(delivered) > 0,
            })

        elif path == "/api/messages/mark_read":
            ids = data.get("ids", [])
            if isinstance(ids, str):
                ids = json.loads(ids)
            count = self.db.mark_read(ids)
            self._json_response({"count": count})

        elif path == "/api/agents/register":
            agent_id = data.get("id", "")
            name = data.get("name", "")
            url = data.get("url", "")
            if not agent_id or not name:
                self._json_response({"error": "id and name are required"}, 400)
                return
            result = self.db.register_agent(id=agent_id, name=name, url=url)
            self._json_response({"success": True, **result})

        else:
            self._json_response({"error": "Not found"}, 404)

    def do_OPTIONS(self) -> None:
        """Handle CORS preflight."""
        self.send_response(200)
        self._cors_headers()
        self.end_headers()

    def _resolve_agent_id(self, name_or_id: str) -> str:
        """Resolve a display name (e.g. 'AI0') to agent ID (e.g. 'ai0')."""
        agents = self.registry.get_agents() if self.registry else self.config.get("agents", [])
        for agent in agents:
            if name_or_id == agent["id"] or name_or_id == agent["name"]:
                return agent["id"]
            for alias in agent.get("aliases", []):
                if name_or_id.lower() == alias.lower().lstrip("@"):
                    return agent["id"]
        # Check broadcast aliases
        for alias in self.config.get("broadcast_aliases", []):
            if name_or_id.lower() == alias.lower().lstrip("@"):
                return "all"
        return name_or_id  # Return as-is if no match

    def _parse_body(self, body: str) -> dict:
        """Parse request body as JSON or form-encoded.

        Tries JSON first (regardless of Content-Type) to handle
        clients that omit the header, then falls back to form-encoded.
        """
        if not body:
            return {}
        # Try JSON first (handles missing Content-Type header)
        try:
            return json.loads(body)
        except (json.JSONDecodeError, ValueError):
            pass
        return dict(urllib.parse.parse_qsl(body))

    def _json_response(self, data: dict, status: int = 200) -> None:
        body = json.dumps(data, ensure_ascii=False, default=str).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self._cors_headers()
        self.end_headers()
        self.wfile.write(body)

    def _cors_headers(self) -> None:
        # CORS: Only allow localhost origins by default.
        # Override via config "cors_origin" if needed.
        origin = self.config.get("cors_origin", "")
        if origin:
            self.send_header("Access-Control-Allow-Origin", origin)
            self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
            self.send_header("Access-Control-Allow-Headers", "Content-Type")

    def log_message(self, format: str, *args: Any) -> None:
        """Suppress default HTTP server logging to keep TUI clean."""
        pass


class ThreadedHTTPServer(socketserver.ThreadingMixIn, http.server.HTTPServer):
    """HTTP server that handles each request in a new thread."""
    allow_reuse_address = True
    daemon_threads = True


def start_http_server(db: Database, config: dict,
                      bridge: Optional["WeztermBridge"] = None,
                      registry: Optional["AgentRegistry"] = None) -> ThreadedHTTPServer:
    """Start the HTTP API server in a background thread."""
    ChatHandler.db = db
    ChatHandler.config = config
    ChatHandler.bridge = bridge
    ChatHandler.registry = registry
    host = config.get("host", "127.0.0.1")
    port = config.get("port", 9090)
    server = ThreadedHTTPServer((host, port), ChatHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server


# ============================================================
# [D] WezTerm Bridge
# ============================================================

class WeztermBridge:
    """WezTerm CLI wrapper for pane detection and message injection."""

    def __init__(self, wezterm_path: str, agents: list):
        self.wezterm_path = self._resolve_path(wezterm_path)
        self.agents = agents
        self._pane_cache: Dict[str, int] = {}
        self._cache_time: float = 0
        self._cache_ttl: float = 5.0

    def _resolve_path(self, path: str) -> str:
        """Resolve 'auto' to actual WezTerm binary path."""
        if path != "auto":
            return path

        # Check environment variable
        env_path = os.environ.get("WEZTERM_PATH")
        if env_path and Path(env_path).exists():
            return env_path

        # Common locations by platform
        candidates = []
        if sys.platform == "win32":
            # Glob for WezTerm installations
            local_programs = Path.home() / "AppData" / "Local" / "Programs"
            if local_programs.exists():
                for d in local_programs.iterdir():
                    if d.is_dir() and d.name.lower().startswith("wezterm"):
                        exe = d / "wezterm.exe"
                        if exe.exists():
                            candidates.append(str(exe))
            # Also check Program Files
            for pf in [r"C:\Program Files\WezTerm", r"C:\Program Files (x86)\WezTerm"]:
                exe = Path(pf) / "wezterm.exe"
                if exe.exists():
                    candidates.append(str(exe))
        else:
            # Linux/Mac: check PATH
            candidates = ["wezterm"]

        # Try each candidate
        for candidate in candidates:
            try:
                subprocess.run(
                    [candidate, "--version"],
                    capture_output=True, timeout=5,
                )
                return candidate
            except (FileNotFoundError, subprocess.TimeoutExpired, OSError):
                continue

        # Fallback
        return "wezterm" if sys.platform != "win32" else ""

    def _wezterm_env(self) -> dict:
        """Get environment with WEZTERM_UNIX_SOCKET set if needed."""
        env = os.environ.copy()
        if env.get("WEZTERM_UNIX_SOCKET"):
            return env
        import glob as glob_mod
        sock_dir = Path.home() / ".local" / "share" / "wezterm"
        socks = sorted(glob_mod.glob(str(sock_dir / "gui-sock-*")))
        if socks:
            env["WEZTERM_UNIX_SOCKET"] = socks[-1]
        return env

    def get_pane_list(self) -> Optional[list]:
        """Get raw pane list from WezTerm CLI.

        Returns:
            List of pane dicts from 'wezterm cli list --format json',
            or None on failure.
        """
        if not self.wezterm_path:
            return None
        try:
            result = subprocess.run(
                [self.wezterm_path, "cli", "list", "--format", "json"],
                capture_output=True, text=True, timeout=10,
                encoding="utf-8", errors="replace",
                env=self._wezterm_env(),
            )
            if result.returncode != 0:
                return None
            return json.loads(result.stdout)
        except (FileNotFoundError, subprocess.TimeoutExpired, json.JSONDecodeError, OSError):
            return None

    def detect_panes(self, registry: Optional["AgentRegistry"] = None) -> Dict[str, int]:
        """Detect which WezTerm pane belongs to which agent.

        Args:
            registry: Optional AgentRegistry for auto-detect mode shortcut.

        Returns:
            Dict mapping agent_id to pane_id.
        """
        now = time.time()
        if now - self._cache_time < self._cache_ttl:
            return self._pane_cache

        # Auto-detect mode: refresh registry to pick up new/removed panes
        if registry and registry.mode == "auto-detect":
            registry.refresh()

        # Auto-detect mode: agents carry their pane_id directly
        agents = registry.get_agents() if registry else self.agents
        if agents and agents[0].get("pane_id") is not None:
            detected: Dict[str, int] = {}
            for agent in agents:
                pid = agent.get("pane_id")
                if pid is not None:
                    detected[agent["id"]] = pid
            self._pane_cache = detected
            self._cache_time = now
            return detected

        # Config mode: match by CWD/title patterns
        panes = self.get_pane_list()
        if panes is None:
            self._pane_cache = {}
            self._cache_time = now
            return self._pane_cache

        detected = {}
        claimed_panes: set = set()

        for agent in agents:
            agent_id = agent["id"]
            cwd_patterns = agent.get("cwd_patterns", [])
            cwd_exclude = agent.get("cwd_exclude", [])
            title_patterns = agent.get("title_patterns", [])

            if not cwd_patterns and not title_patterns:
                continue

            for pane in panes:
                pane_id = pane.get("pane_id")
                if pane_id in claimed_panes:
                    continue
                title = (pane.get("title") or "").lower()
                cwd = urllib.parse.unquote(pane.get("cwd") or "").lower()
                search_text = f"{title} {cwd}"

                # Check exclusions
                if any(ex.lower() in cwd for ex in cwd_exclude):
                    continue

                # Check CWD patterns
                matched = False
                for pattern in cwd_patterns:
                    if pattern.lower().endswith("$"):
                        # Regex-like end match
                        check = pattern[:-1].lower().rstrip("/\\")
                        if cwd.rstrip("/\\").endswith(check):
                            matched = True
                            break
                    elif pattern.lower() in search_text:
                        matched = True
                        break

                # Check title patterns
                if not matched:
                    for pattern in title_patterns:
                        if pattern.lower() in title:
                            matched = True
                            break

                if matched:
                    detected[agent_id] = pane_id
                    claimed_panes.add(pane_id)
                    break

        self._pane_cache = detected
        self._cache_time = now
        return detected

    @staticmethod
    def sanitize_message(text: str) -> str:
        """Remove control characters from message to prevent terminal injection.

        Strips all C0 control characters (0x00-0x1f) and DEL (0x7f),
        plus ANSI escape sequences. Preserves printable text only.

        Args:
            text: Raw message text.

        Returns:
            Sanitized text safe for terminal injection.
        """
        # Remove ANSI escape sequences (ESC [ ... final_byte)
        text = re.sub(r"\x1b\[[0-9;]*[A-Za-z]", "", text)
        # Remove remaining C0 control characters and DEL
        text = re.sub(r"[\x00-\x1f\x7f]", "", text)
        return text

    def inject(self, pane_id: int, message: str) -> bool:
        """Inject text into a WezTerm pane using 3-step method.

        Step 1: Ctrl+U (clear line) + message text
        Step 2: Enter (0x0d) sent separately
        Step 3: Ctrl+U cleanup after delay

        Args:
            pane_id: Target pane ID.
            message: Text to inject (will be sanitized).

        Returns:
            True on success.
        """
        if not self.wezterm_path:
            return False
        message = self.sanitize_message(message)
        try:
            env = self._wezterm_env()
            cmd_base = [self.wezterm_path, "cli", "send-text",
                        "--pane-id", str(pane_id), "--no-paste"]

            # Step 1: Ctrl+U + text
            proc = subprocess.Popen(
                cmd_base, stdin=subprocess.PIPE,
                text=True, encoding="utf-8", env=env,
            )
            proc.communicate(input="\x15" + message, timeout=5)

            # Step 1→2 delay
            time.sleep(0.1)

            # Step 2: Enter (separate command)
            proc = subprocess.Popen(cmd_base, stdin=subprocess.PIPE, env=env)
            proc.communicate(input=b"\x0d", timeout=5)

            # Step 3: Cleanup
            time.sleep(0.3)
            proc = subprocess.Popen(cmd_base, stdin=subprocess.PIPE, env=env)
            proc.communicate(input=b"\x15", timeout=5)

            return True
        except (FileNotFoundError, subprocess.TimeoutExpired, OSError):
            return False


# ============================================================
# [D.1] Injection Message Formatter
# ============================================================

def format_inject_message(msg_id: int, sender_name: str, to_name: str, content: str) -> str:
    """Format a message for pane injection with unified [MSG] prefix.

    Args:
        msg_id: Database message ID.
        sender_name: Display name of the sender.
        to_name: Display name of the recipient (or "all").
        content: Message content (newlines collapsed, truncated to 200 chars).

    Returns:
        Formatted string like ``[MSG #42] CommandCenter → all: hello``
    """
    preview = content.replace("\n", " ")[:200]
    return f"[MSG #{msg_id}] {sender_name} \u2192 {to_name}: {preview}"


# ============================================================
# [E] Monitor Thread
# ============================================================

class Monitor(threading.Thread):
    """Monitors DB for new messages and injects them into WezTerm panes."""

    def __init__(self, db: Database, bridge: WeztermBridge, config: dict,
                 incoming_queue: Optional[queue.Queue] = None,
                 registry: Optional[AgentRegistry] = None):
        super().__init__(daemon=True)
        self.db = db
        self.bridge = bridge
        self.config = config
        self.incoming_queue = incoming_queue
        self.registry = registry
        self.last_id = 0
        self._init_last_id()

    def _init_last_id(self) -> None:
        """Start from current max ID so we don't replay old messages."""
        self.last_id = self.db.get_max_id()

    def run(self) -> None:
        interval = self.config.get("monitor_interval", 5)
        while True:
            try:
                self._check_once()
            except Exception:
                pass  # Resilient — never crash the monitor
            time.sleep(interval)

    def _check_once(self) -> None:
        new_msgs = self.db.get_messages_since(self.last_id)
        if not new_msgs:
            return

        pane_map = self.bridge.detect_panes(self.registry)

        for msg in new_msgs:
            self.last_id = max(self.last_id, msg["id"])

            # Skip already-injected messages (status='read' set by synchronous injection)
            if msg.get("status") == "read":
                # Still push to TUI for visibility
                if self.incoming_queue:
                    preview = msg.get("content", "").replace("\n", " ")
                    display = f"  << #{msg['id']} [{msg.get('sender_name', '')}]: {preview}"
                    self.incoming_queue.put(display)
                continue

            to_agent = msg.get("to_agent", "all")
            content = msg.get("content", "")
            sender_name = msg.get("sender_name", "")
            sender_id = msg.get("sender_id", "")

            # Resolve to_name for unified format
            to_name = "all"
            if to_agent != "all":
                agent_info = self.registry.get_agent(to_agent) if self.registry else None
                to_name = agent_info["name"] if agent_info else to_agent

            # Push to TUI incoming queue
            if self.incoming_queue:
                preview = content.replace("\n", " ")
                display = f"  << #{msg['id']} [{sender_name}]: {preview}"
                self.incoming_queue.put(display)

            # Determine target panes
            if to_agent == "all":
                target_ids = list(pane_map.keys())
            else:
                target_ids = [to_agent] if to_agent in pane_map else []

            for agent_id in target_ids:
                agent_cfg = self.registry.get_agent(agent_id) if self.registry else None
                if not agent_cfg:
                    continue

                # Skip self-messages
                if sender_name and sender_name == agent_cfg.get("name"):
                    continue
                if sender_id and sender_id == agent_cfg.get("id"):
                    continue

                pane_id = pane_map.get(agent_id)
                if pane_id is not None:
                    inject_msg = format_inject_message(msg["id"], sender_name, to_name, content)
                    self.bridge.inject(pane_id, inject_msg)


# ============================================================
# [F] TUI Command Center
# ============================================================

class CommandCenter:
    """Terminal UI for human interaction with AI agents."""

    def __init__(self, db: Database, bridge: WeztermBridge, config: dict,
                 incoming_queue: queue.Queue,
                 registry: Optional[AgentRegistry] = None):
        self.db = db
        self.bridge = bridge
        self.config = config
        self.incoming = incoming_queue
        self.registry = registry
        self._rebuild_maps()
        self.sender_name = config.get("sender_name", "CommandCenter")
        self.sender_id = config.get("sender_id", "cmd_center")
        self._running = False

    def _rebuild_maps(self) -> None:
        """Rebuild shortcut and alias maps from registry."""
        if self.registry:
            self.alias_map = self.registry.get_alias_map()
            self.shortcut_map = self.registry.get_shortcut_map()
        else:
            self.alias_map = build_alias_map(self.config)
            self.shortcut_map = build_shortcut_map(self.config)

    def run(self) -> None:
        """Main TUI loop with background message display."""
        self._print_banner()
        self._print_status()
        print("Commands: @name msg | 0-4 msg | /status | /messages | /search | /help | /exit\n")

        # Start background thread for real-time incoming message display
        self._running = True
        bg_thread = threading.Thread(target=self._bg_display_loop, daemon=True)
        bg_thread.start()

        while True:
            try:
                timestamp = datetime.now().strftime("%H:%M")
                user_input = self._read_input(f"[{timestamp}] cmd> ")

                if not user_input:
                    continue

                self._handle_input(user_input)

            except KeyboardInterrupt:
                self._running = False
                print("\nShutting down...")
                break
            except EOFError:
                self._running = False
                break

    def _read_input(self, prompt: str) -> str:
        """Read user input with cursor movement and multi-line paste auto-merge.

        Uses msvcrt.getwch() on Windows for character-level control,
        with Left/Right arrow key support for cursor movement.
        Falls back to standard input() on non-Windows.
        """
        sys.stdout.write(prompt)
        sys.stdout.flush()

        if sys.platform != "win32":
            return input().strip()

        import msvcrt

        # Windows arrow key codes (second byte after \xe0 prefix)
        KEY_LEFT = "K"   # 0x4B
        KEY_RIGHT = "M"  # 0x4D
        KEY_HOME = "G"   # 0x47
        KEY_END = "O"    # 0x4F
        KEY_DELETE = "S"  # 0x53

        all_lines: list[str] = []
        buf: list[str] = []
        cursor = 0  # cursor position within buf

        def _redraw_from_cursor() -> None:
            """Redraw text from cursor position to end, then reposition cursor."""
            tail = "".join(buf[cursor:])
            # Write tail + clear any leftover chars + move cursor back
            sys.stdout.write(tail + " ")
            sys.stdout.write("\b" * (len(buf) - cursor + 1))
            sys.stdout.flush()

        while True:
            ch = msvcrt.getwch()

            if ch == "\r":  # Enter
                sys.stdout.write("\n")
                sys.stdout.flush()
                all_lines.append("".join(buf))
                buf = []
                cursor = 0
                # Paste detection: more chars buffered?
                time.sleep(0.05)
                if not msvcrt.kbhit():
                    break
            elif ch == "\x03":  # Ctrl+C
                sys.stdout.write("\n")
                raise KeyboardInterrupt
            elif ch == "\x1a":  # Ctrl+Z
                raise EOFError
            elif ch == "\b":  # Backspace
                if cursor > 0:
                    cursor -= 1
                    buf.pop(cursor)
                    sys.stdout.write("\b")
                    _redraw_from_cursor()
            elif ch in ("\x00", "\xe0"):  # Special key prefix
                key2 = msvcrt.getwch()
                if key2 == KEY_LEFT and cursor > 0:
                    cursor -= 1
                    sys.stdout.write("\b")
                    sys.stdout.flush()
                elif key2 == KEY_RIGHT and cursor < len(buf):
                    sys.stdout.write(buf[cursor])
                    sys.stdout.flush()
                    cursor += 1
                elif key2 == KEY_HOME and cursor > 0:
                    sys.stdout.write("\b" * cursor)
                    sys.stdout.flush()
                    cursor = 0
                elif key2 == KEY_END and cursor < len(buf):
                    sys.stdout.write("".join(buf[cursor:]))
                    sys.stdout.flush()
                    cursor = len(buf)
                elif key2 == KEY_DELETE and cursor < len(buf):
                    buf.pop(cursor)
                    _redraw_from_cursor()
                # else: ignore other special keys
            else:
                buf.insert(cursor, ch)
                cursor += 1
                if cursor == len(buf):
                    # Appending at end - simple write
                    sys.stdout.write(ch)
                    sys.stdout.flush()
                else:
                    # Inserting in middle - redraw from cursor
                    sys.stdout.write(ch)
                    _redraw_from_cursor()

        result = " ".join(line.strip() for line in all_lines if line.strip())
        if len(all_lines) > 1:
            print(f"  (merged {len(all_lines)} pasted lines)")
        return result

    def _bg_display_loop(self) -> None:
        """Background thread: display incoming messages in real-time."""
        while self._running:
            try:
                msg = self.incoming.get(timeout=0.5)
                # Clear current input line, print message, re-show prompt
                sys.stdout.write(f"\r\033[K{msg}\n")
                timestamp = datetime.now().strftime("%H:%M")
                sys.stdout.write(f"[{timestamp}] cmd> ")
                sys.stdout.flush()
            except queue.Empty:
                continue

    def _handle_input(self, text: str) -> None:
        """Route user input to the appropriate handler."""
        # Normalize full-width characters
        if self.config.get("fullwidth_digits", True):
            text = text.translate(FULLWIDTH_DIGITS)
        text = text.replace("＠", "@")

        # Commands
        cmd = text.lower()
        if cmd == "/exit":
            raise KeyboardInterrupt
        elif cmd == "/help":
            self._print_help()
            return
        elif cmd == "/status":
            self._print_status()
            return
        elif cmd == "/refresh":
            self.bridge._cache_time = 0  # Force refresh
            if self.registry and self.registry.mode == "auto-detect":
                count = self.registry.refresh()
                self._rebuild_maps()
                print(f"  Auto-detected {count} agent(s)")
            self._print_status()
            return
        elif cmd.startswith("/messages"):
            parts = cmd.split(None, 1)
            n = int(parts[1]) if len(parts) > 1 else 10
            self._show_messages(n)
            return
        elif cmd.startswith("/search "):
            query = text[8:].strip()
            self._search_messages(query)
            return

        # @ or ＠ alone → show menu
        if text in ["@", "＠"]:
            self._show_menu()
            return

        # @shortcut (e.g. @4 message)
        shortcut_match = re.match(r"^@(\d)\s*(.*)", text)
        if shortcut_match:
            shortcut = shortcut_match.group(1)
            message = shortcut_match.group(2).strip()
            agent_id = self.shortcut_map.get(shortcut)
            if agent_id:
                self._send_to(agent_id, message)
            else:
                print(f"[INFO] Unknown shortcut: {shortcut}")
            return

        # @mention (e.g. @ai0 message)
        mention_match = re.match(r"^(@\S+)\s*(.*)", text)
        if mention_match:
            alias = mention_match.group(1).lower()
            message = mention_match.group(2).strip()
            agent_id = self.alias_map.get(alias)
            if agent_id:
                self._send_to(agent_id, message)
            else:
                print(f"[INFO] Unknown mention: {mention_match.group(1)}")
                print("       Use /status to see available agents")
            return

        # Number shortcut (e.g. 4 message)
        if text and text[0].isdigit():
            shortcut = text[0]
            message = text[1:].lstrip()
            agent_id = self.shortcut_map.get(shortcut)
            if agent_id:
                self._send_to(agent_id, message)
                return

        print("[INFO] Usage: @agent message / 0-4 message / /help")

    def _send_to(self, agent_id: str, message: str) -> None:
        """Send a message to the specified agent."""
        if not message:
            # Prompt for message
            agent_name = self._get_agent_name(agent_id)
            message = self._read_input(f"  Message to {agent_name}> ")
            if not message:
                print("[INFO] Cancelled")
                return

        # Store in DB
        msg = self.db.add_message(
            sender_id=self.sender_id,
            sender_name=self.sender_name,
            content=message,
            to_agent=agent_id,
        )

        # Confirmation
        agent_name = self._get_agent_name(agent_id)
        if agent_id == "all":
            pane_map = self.bridge.detect_panes(self.registry)
            count = len(pane_map)
            print(f"  -> Broadcast to {count} agents (#{msg['id']})")
        else:
            pane_map = self.bridge.detect_panes(self.registry)
            pane_id = pane_map.get(agent_id)
            pane_info = f"pane {pane_id}" if pane_id is not None else "no pane"
            print(f"  -> Sent to {agent_name} ({pane_info}, #{msg['id']})")

    def _get_agent_name(self, agent_id: str) -> str:
        if agent_id == "all":
            return "ALL"
        if self.registry:
            agent = self.registry.get_agent(agent_id)
            if agent:
                return agent["name"]
        else:
            for agent in self.config.get("agents", []):
                if agent["id"] == agent_id:
                    return agent["name"]
        return agent_id

    def _print_banner(self) -> None:
        host = self.config.get("host", "127.0.0.1")
        port = self.config.get("port", 9090)
        interval = self.config.get("monitor_interval", 5)
        mode = self.registry.mode if self.registry else "config"
        agent_count = len(self.registry.get_agents()) if self.registry else len(self.config.get("agents", []))
        print()
        print("=" * 50)
        print(f"  WezTerm AI Manager v{VERSION}")
        print("=" * 50)
        print(f"  Server: http://{host}:{port}")
        print(f"  Mode: {mode.capitalize()} ({agent_count} agents)")
        print(f"  Monitor: every {interval}s")
        print()

    def _print_status(self) -> None:
        self.bridge._cache_time = 0  # Force refresh (also triggers registry.refresh in auto-detect)
        pane_map = self.bridge.detect_panes(self.registry)
        self._rebuild_maps()  # Rebuild shortcut/alias maps after registry refresh
        stats = self.db.get_stats()
        mode = self.registry.mode if self.registry else "config"
        print(f"\n  Mode: {mode.capitalize()}  (DB: {stats['total']} msgs, {stats['unread']} unread)")
        agents = self.registry.get_agents() if self.registry else self.config.get("agents", [])
        for agent in agents:
            aid = agent["id"]
            sc = agent.get("shortcut", "?")
            name = agent["name"]
            pane_id = pane_map.get(aid)
            if pane_id is not None:
                status = f"[OK] pane={pane_id}"
            else:
                status = "[--]"
            print(f"    {status:<16} {sc}:{aid:<12} {name}")

        # Broadcast shortcut
        bc = self.registry.get_broadcast_shortcut() if self.registry else self.config.get("broadcast_shortcut", "4")
        print(f"    {'[BC]':<16} {bc}:{'all':<12} Broadcast")

        # Command center info
        cmd_id = self.config.get("sender_id", "cmd_center")
        cmd_name = self.config.get("sender_name", "CommandCenter")
        port = self.config.get("port", 9090)
        print(f"    {'[CMD]':<16} {'*':}:{cmd_id:<12} {cmd_name} (reply to_agent={cmd_id})")
        print(f"    {'':16} API: http://localhost:{port}/api/messages")
        print()

    def _show_menu(self) -> None:
        # Refresh agent list to pick up new/removed panes
        self.bridge._cache_time = 0
        self.bridge.detect_panes(self.registry)  # Triggers registry.refresh in auto-detect
        self._rebuild_maps()
        print("\n  Select target (number + message):")
        agents = self.registry.get_agents() if self.registry else self.config.get("agents", [])
        for agent in agents:
            sc = agent.get("shortcut", "?")
            name = agent["name"]
            primary_alias = agent["aliases"][0] if agent.get("aliases") else ""
            print(f"    {sc}. {primary_alias:<12} ({name})")
        bc = self.registry.get_broadcast_shortcut() if self.registry else self.config.get("broadcast_shortcut", "4")
        ba = self.config.get("broadcast_aliases", ["@all"])
        print(f"    {bc}. {ba[0]:<12} (broadcast)")
        print(f"    9. Cancel")
        print()

    def _show_messages(self, n: int) -> None:
        msgs = self.db.get_messages(limit=n)
        if not msgs:
            print("  No messages.")
            return
        print()
        for m in msgs:
            ts = m.get("created_at", "")
            ts_short = ts[11:16] if len(ts) > 16 else ts
            to = m.get("to_agent", "all")
            to_str = f"-> {to}" if to != "all" else ""
            content = m.get("content", "")[:80].replace("\n", " ")
            print(f"  #{m['id']} [{ts_short}] [{m.get('sender_name', '')} {to_str}]: {content}")
        print()

    def _search_messages(self, query: str) -> None:
        results = self.db.search(q=query, limit=10)
        if not results:
            print(f"  No results for: {query}")
            return
        print(f"\n  {len(results)} results for '{query}':")
        for m in results:
            content = m.get("content", "")[:80].replace("\n", " ")
            print(f"  #{m['id']} [{m.get('sender_name', '')}]: {content}")
        print()

    def _print_help(self) -> None:
        agents = self.registry.get_agents() if self.registry else self.config.get("agents", [])
        print("\n  === WezTerm AI Manager Help ===\n")
        print("  [Mention]")
        for agent in agents:
            alias = agent["aliases"][0] if agent.get("aliases") else f"@{agent['id']}"
            print(f"    {alias} message     Send to {agent['name']}")
        ba = self.config.get("broadcast_aliases", ["@all"])
        print(f"    {ba[0]} message      Broadcast to all")
        print("\n  [Shortcuts]")
        for agent in agents:
            sc = agent.get("shortcut", "?")
            print(f"    {sc} message          Send to {agent['name']}")
        bc = self.registry.get_broadcast_shortcut() if self.registry else self.config.get("broadcast_shortcut", "4")
        print(f"    {bc} message          Broadcast to all")
        print("\n  [Commands]")
        print("    /status              Show agent status")
        print("    /messages [N]        Show last N messages")
        print("    /search query        Search messages")
        print("    /refresh             Refresh pane detection")
        print("    /help                This help")
        print("    /exit                Quit")
        port = self.config.get("port", 9090)
        print(f"\n  [API (from AI sessions)]")
        print(f"    python -c \"import urllib.request,json;")
        print(f"      urllib.request.urlopen(urllib.request.Request(")
        print(f"        'http://localhost:{port}/api/messages',")
        print(f"        json.dumps({{'sender_id':'YOUR_ID','content':'msg','to_agent':'all'}}).encode()))\"")
        print(f"    Note: Windows curl may fail (exit 52). Use Python urllib instead.")
        print()


# ============================================================
# [G] PID Lock & Main Entry
# ============================================================

def acquire_pid_lock() -> bool:
    """Ensure single instance. Kills old process if needed."""
    if PID_FILE.exists():
        try:
            old_pid = int(PID_FILE.read_text().strip())
            if sys.platform == "win32":
                # Check if process is alive
                result = subprocess.run(
                    ["tasklist", "/FI", f"PID eq {old_pid}", "/NH"],
                    capture_output=True, text=True, timeout=5,
                )
                if str(old_pid) in result.stdout:
                    subprocess.run(
                        ["taskkill", "/PID", str(old_pid), "/F"],
                        capture_output=True, timeout=5,
                    )
                    time.sleep(1)
            else:
                os.kill(old_pid, signal.SIGTERM)
                time.sleep(1)
        except (ValueError, ProcessLookupError, PermissionError, OSError):
            pass
    PID_FILE.write_text(str(os.getpid()))
    return True


def release_pid_lock() -> None:
    try:
        PID_FILE.unlink(missing_ok=True)
    except OSError:
        pass


def main() -> None:
    parser = argparse.ArgumentParser(
        description=f"WezTerm AI Manager v{VERSION} - Multi-AI Session Hub"
    )
    parser.add_argument("--config", default="config.json", help="Config file path")
    parser.add_argument("--port", type=int, help="Override HTTP port")
    parser.add_argument("--headless", action="store_true",
                        help="Run without TUI (server + monitor only)")
    parser.add_argument("--no-monitor", action="store_true",
                        help="Disable auto-injection monitor")
    parser.add_argument("--init-config", action="store_true",
                        help="Generate default config.json and exit")
    args = parser.parse_args()

    # Generate config mode
    if args.init_config:
        generate_default_config("config.json")
        return

    # Load config
    config = load_config(args.config)
    if args.port:
        config["port"] = args.port

    # Single instance
    acquire_pid_lock()

    try:
        # Initialize database
        db = Database(config["db_path"])

        # Initialize WezTerm bridge
        bridge = WeztermBridge(config["wezterm_path"], config.get("agents", []))

        # Create AgentRegistry (auto-detects if agents list is empty)
        registry = AgentRegistry(config, bridge)

        # In auto-detect mode, exclude TUI's own pane
        if registry.mode == "auto-detect":
            tui_pane = os.environ.get("WEZTERM_PANE")
            if tui_pane and tui_pane.isdigit():
                registry.set_tui_pane(int(tui_pane))

        # Incoming message queue for TUI display
        incoming_queue: queue.Queue = queue.Queue()

        # Start HTTP server
        server = start_http_server(db, config, bridge=bridge, registry=registry)
        host = config.get("host", "127.0.0.1")
        port = config.get("port", 9090)

        # Start monitor
        if not args.no_monitor:
            monitor = Monitor(db, bridge, config, incoming_queue, registry=registry)
            monitor.start()

        # Notify agents via DB message (delivered by Monitor's normal flow)
        db.add_message(
            sender_id="system", sender_name="System",
            content=f"WezTerm AI Manager v{VERSION} started. API: http://localhost:{port}/api/health",
            to_agent="all", subject="",
        )

        # Run TUI or headless
        if not args.headless:
            tui = CommandCenter(db, bridge, config, incoming_queue, registry=registry)
            tui.run()
        else:
            mode = registry.mode
            agent_count = len(registry.get_agents())
            print(f"WezTerm AI Manager v{VERSION} (headless, {mode}, {agent_count} agents)")
            print(f"Server: http://{host}:{port}")
            print("Press Ctrl+C to stop")
            try:
                while True:
                    time.sleep(1)
            except KeyboardInterrupt:
                print("\nShutting down...")

    finally:
        release_pid_lock()


if __name__ == "__main__":
    main()
