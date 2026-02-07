#!/usr/bin/env python3
"""Save WezTerm pane text contents to timestamped files.

Called from wezterm.lua Session Save menu.
Handles WezTerm socket detection automatically.

Usage:
    # Save all panes
    python wezterm_sessions_save.py --wezterm-path <path> --base-dir <dir>

    # Save a specific pane only
    python wezterm_sessions_save.py --wezterm-path <path> --base-dir <dir> --pane-id 5
"""

import argparse
import glob
import io
import json
import os
import subprocess
import sys
import urllib.parse
from datetime import datetime
from pathlib import Path

# Windows stdout UTF-8 fix
if sys.platform == "win32":
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")
    sys.stderr = io.TextIOWrapper(sys.stderr.buffer, encoding="utf-8")


def find_socket() -> str:
    """Find the WezTerm Unix socket path."""
    env_sock = os.environ.get("WEZTERM_UNIX_SOCKET")
    if env_sock:
        return env_sock
    sock_dir = Path.home() / ".local" / "share" / "wezterm"
    socks = sorted(glob.glob(str(sock_dir / "gui-sock-*")))
    return socks[-1] if socks else ""


def pane_name_from_cwd(cwd: str, pane_id: int) -> str:
    """Extract a readable name from a pane's CWD URL."""
    cwd_clean = cwd.rstrip("/").replace("\\", "/")
    if cwd_clean.startswith("file:///"):
        cwd_clean = cwd_clean[len("file:///"):]
    cwd_clean = urllib.parse.unquote(cwd_clean)
    return cwd_clean.split("/")[-1] if "/" in cwd_clean else f"pane-{pane_id}"


def save_pane(wt: str, env: dict, pane_id: int, name: str, out_dir: Path) -> bool:
    """Save a single pane's text to a file. Returns True on success."""
    try:
        result = subprocess.run(
            [wt, "cli", "get-text", "--pane-id", str(pane_id)],
            capture_output=True, text=True, timeout=10,
            encoding="utf-8", errors="replace", env=env,
        )
        text = result.stdout
        filename = f"pane_{pane_id}_{name}.txt"
        (out_dir / filename).write_text(text, encoding="utf-8")
        lines = len(text.splitlines())
        print(f"  {filename}  ({lines} lines)")
        return True
    except (subprocess.TimeoutExpired, OSError) as e:
        print(f"  pane_{pane_id}: FAILED ({e})")
        return False


def main() -> None:
    parser = argparse.ArgumentParser(description="Save WezTerm pane contents")
    parser.add_argument("--wezterm-path", default="wezterm", help="Path to wezterm executable")
    parser.add_argument("--base-dir", default=".", help="Base directory for output")
    parser.add_argument("--pane-id", type=int, default=None, help="Save only this pane (omit for all)")
    args = parser.parse_args()

    wt = args.wezterm_path
    base = Path(args.base_dir)

    # Set up environment with socket
    env = os.environ.copy()
    sock = find_socket()
    if sock:
        env["WEZTERM_UNIX_SOCKET"] = sock

    # Get pane list
    try:
        result = subprocess.run(
            [wt, "cli", "list", "--format", "json"],
            capture_output=True, text=True, timeout=10,
            encoding="utf-8", errors="replace", env=env,
        )
        if result.returncode != 0:
            print(f"Error: wezterm cli list failed: {result.stderr.strip()}")
            input("Press Enter to close...")
            sys.exit(1)
        panes = json.loads(result.stdout)
    except (FileNotFoundError, json.JSONDecodeError, subprocess.TimeoutExpired) as e:
        print(f"Error: {e}")
        input("Press Enter to close...")
        sys.exit(1)

    if not panes:
        print("No panes found.")
        input("Press Enter to close...")
        return

    # Filter to specific pane if requested
    if args.pane_id is not None:
        panes = [p for p in panes if p.get("pane_id") == args.pane_id]
        if not panes:
            print(f"Pane {args.pane_id} not found.")
            input("Press Enter to close...")
            return

    # Create output directory
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    out_dir = base / "wezterm_sessions" / ts
    out_dir.mkdir(parents=True, exist_ok=True)

    # Save pane(s)
    count = len(panes)
    label = f"pane {args.pane_id}" if args.pane_id is not None else f"{count} panes"
    print(f"Saving {label}...")

    for p in panes:
        pane_id = p.get("pane_id")
        name = pane_name_from_cwd(p.get("cwd", ""), pane_id)
        save_pane(wt, env, pane_id, name, out_dir)

    print(f"\nSaved to: {out_dir}")
    input("\nPress Enter to close...")


if __name__ == "__main__":
    main()
