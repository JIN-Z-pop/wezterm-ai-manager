# WezTerm AI Manager

**English** | [日本語](README_ja.md)

A standalone tool for managing multiple Claude Code (or any AI) sessions through [WezTerm](https://wezfurlong.org/wezterm/) terminal. Send @mention-routed messages that automatically get injected into the correct AI session pane.

## Security Notice

This tool is designed for **trusted local networks only**. It does not include authentication or encryption. Do not expose the API to untrusted networks without additional security measures (VPN, reverse proxy with auth, etc.).

- The HTTP API has **no built-in authentication**
- Default bind address is `127.0.0.1` (localhost only)
- To allow remote access, change `host` to `0.0.0.0` and use a VPN (e.g. Tailscale)
- Message injection is sanitized against control characters, but treat the API as privileged

## Features

- **Zero external dependencies** - Python 3.10+ stdlib only
- **Single-file hub** (`wezterm_ai_manager.py`) - HTTP server + monitor + TUI in one file
- **@mention routing** - Messages are delivered to the correct AI pane via `to_agent` field
- **Auto-detect mode** - No config needed; discovers AI panes from WezTerm CWD automatically
- **Name resolution** - `to_agent` accepts agent ID, display name, or alias
- **Synchronous injection** - POST `/api/messages` injects immediately and returns `injected: true`
- **3-step injection** - Reliable text insertion (Ctrl+U -> text -> Enter -> cleanup)
- **TUI command center** - Human-friendly interface with @mention and number shortcuts
- **Headless mode** - Run as a background service without TUI
- **Session save** - Save pane text contents to timestamped files
- **WezTerm menu integration** - Right-click / Ctrl+Shift+Space management panel
- **Remote AI support** - Access via network (e.g. Tailscale) for multi-PC setups

## Quick Start

### Option A: Auto-detect mode (zero config)

```bash
# Just run it - agents are discovered from WezTerm panes automatically
python wezterm_ai_manager.py
```

When `agents` is empty (`[]`) or omitted, the manager scans WezTerm panes and creates agents from each pane's working directory name. No `config.json` needed.

### Option B: Explicit agent config

```bash
# 1. Copy and edit the example config
cp config.example.json config.json
# Edit config.json with your agent definitions

# 2. Run with TUI
python wezterm_ai_manager.py

# Or run headless (server + monitor only)
python wezterm_ai_manager.py --headless
```

You can also generate a default config:

```bash
python wezterm_ai_manager.py --init-config
```

## Requirements

- Python 3.10+
- [WezTerm](https://wezfurlong.org/wezterm/) terminal (for pane injection)
- No pip packages needed

## Configuration

Copy `config.example.json` to `config.json` and edit:

```json
{
    "port": 9090,
    "host": "127.0.0.1",
    "db_path": "~/.wezterm-ai-manager/chat.db",
    "wezterm_path": "auto",
    "monitor_interval": 5,
    "agents": [
        {
            "id": "ai0",
            "name": "AI0",
            "aliases": ["@ai0", "@main"],
            "shortcut": "0",
            "cwd_patterns": ["my-project/$"],
            "cwd_exclude": [],
            "title_patterns": ["claude"]
        }
    ],
    "broadcast_aliases": ["@all", "@everyone"],
    "broadcast_shortcut": "4",
    "fullwidth_digits": true,
    "sender_name": "CommandCenter",
    "sender_id": "cmd_center",
    "protected_senders": [],
    "cors_origin": ""
}
```

### Auto-Detect Mode

Set `"agents": []` (or omit the key entirely) to enable auto-detect mode. The manager will:

1. Query `wezterm cli list --format json` to get all active panes
2. Create an agent for each pane, using the CWD directory name as the agent name
3. Exclude the TUI's own pane (detected via `WEZTERM_PANE` environment variable)
4. Refresh the agent list on each monitor cycle

This is ideal for getting started quickly or when your pane layout changes frequently.

### Agent Fields

| Field | Description |
|-------|-------------|
| `id` | Unique identifier used in API (`to_agent` field) |
| `name` | Display name |
| `aliases` | @mention triggers (e.g. `["@ai0", "@main"]`) |
| `shortcut` | Single digit for TUI number shortcuts |
| `cwd_patterns` | Patterns to match pane CWD. Suffix `$` = end-match |
| `cwd_exclude` | CWD substrings that exclude a pane from matching |
| `title_patterns` | Patterns to match pane title |

### Config Options

| Option | Default | Description |
|--------|---------|-------------|
| `port` | `9090` | HTTP server port |
| `host` | `127.0.0.1` | Bind address (use `0.0.0.0` for remote access over VPN) |
| `db_path` | `~/.wezterm-ai-manager/chat.db` | SQLite database path |
| `wezterm_path` | `auto` | WezTerm CLI path (`auto` for auto-detect) |
| `monitor_interval` | `5` | Seconds between DB poll cycles |
| `fullwidth_digits` | `true` | Accept full-width digits (Japanese input) |
| `protected_senders` | `[]` | Sender IDs that are blocked from posting messages |
| `cors_origin` | `""` | CORS Allow-Origin header (empty = no CORS headers) |

## Usage

### TUI Command Center (Main Feature)

The TUI command center is an interactive interface for sending messages to AI sessions.

```
$ python wezterm_ai_manager.py

==================================================
  WezTerm AI Manager v1.0.0
==================================================
  Server: http://127.0.0.1:9090
  Monitor: every 5s
    [OK] pane=0  0:ai0  AI0
    [OK] pane=3  1:ai1  AI1
    [BC]         4:all  Broadcast

[12:00] cmd>
```

#### Number Shortcuts (Recommended)

**Number shortcuts are the simplest way to send messages.** Just type a digit followed by your message:

```
[12:00] cmd> 0 Check the latest data         → Send to AI0
[12:01] cmd> 1 Please review the PR           → Send to AI1
[12:02] cmd> 4 Everyone, report your status   → Broadcast to all agents
```

The digit-to-agent mapping is defined by the `shortcut` field in `config.json`. Full-width digits are also accepted, so you can type without switching input modes (useful for Japanese/CJK input):

```
[12:03] cmd> ０hello                          → Send to AI0 (full-width OK)
[12:04] cmd> ４status report please            → Broadcast (full-width OK)
```

#### @mention Sending

You can also use agent names or aliases:

```
[12:05] cmd> @ai0 Run the tests               → Send to ai0
[12:06] cmd> @main Please build                → Send to ai0 via "main" alias
[12:07] cmd> @all Stop working                 → Broadcast to all agents
```

Type `@` alone to see a target selection menu:

```
[12:08] cmd> @

  Select target (number + message):
    0. @AI0       (AI0)
    1. @AI1       (AI1)
    3. @all       (broadcast)
    9. Cancel
```

#### TUI Commands

| Command | Description |
|---------|-------------|
| `0 message` | Send to a specific agent via number shortcut |
| `4 message` | Broadcast (number configurable via `broadcast_shortcut`) |
| `@name message` | Send to agent via @mention |
| `@` | Show target selection menu |
| `/status` | Show all agents and pane connection status |
| `/messages [N]` | Show last N messages (default 10) |
| `/search keyword` | Search messages by keyword |
| `/refresh` | Re-run pane detection |
| `/help` | Show help |
| `/exit` | Quit |

#### Real-time Message Display

While the TUI is running, incoming messages from other AIs or the API are displayed in real-time:

```
[12:10] cmd>
  << #42 [AI0]: Code review complete. 3 suggestions.
[12:10] cmd>
  << #43 [AI1]: All tests passed.
[12:10] cmd>
```

Messages appear even while you're typing, and your input is preserved.

### Headless Mode

```bash
python wezterm_ai_manager.py --headless
```

Runs HTTP server + monitor without TUI. Use this to run the manager as a background service. Messages can only be sent/received via the API.

### CLI Options

| Flag | Description |
|------|-------------|
| `--config PATH` | Config file path (default: `config.json`) |
| `--port PORT` | Override HTTP port |
| `--headless` | Run without TUI |
| `--no-monitor` | Disable WezTerm injection monitor |
| `--init-config` | Generate default `config.json` and exit |

## HTTP API

### Endpoints

| Method | Path | Description |
|--------|------|-------------|
| GET | `/api/health` | Health check |
| GET | `/api/messages` | Get messages |
| POST | `/api/messages` | Send a message (with synchronous injection) |
| POST | `/api/messages/to_ai` | Send to AI (MCP-compatible alias) |
| GET | `/api/messages/unread` | Get unread messages |
| POST | `/api/messages/mark_read` | Mark messages as read |
| GET | `/api/messages/search` | Search messages |
| GET | `/api/agents` | List registered remote agents |
| POST | `/api/agents/register` | Register a remote agent |

### Synchronous Injection

POST `/api/messages` injects the message into the target pane immediately (in the same request) and returns the result:

```json
{
  "success": true,
  "id": 42,
  "delivered_to": ["ai0"],
  "pane_count": 1,
  "injected": true
}
```

When `injected` is `true`, the message was already delivered to the pane. The background monitor will skip it to avoid duplicates.

### Name Resolution

The `to_agent` field (and `to_ai` on `/api/messages/to_ai`) accepts:

- **Agent ID**: `"ai0"` (exact match)
- **Display name**: `"AI0"` (resolved to the matching agent ID)
- **Alias**: `"main"` or `"@main"` (resolved via the agent's `aliases` list)
- **Broadcast**: `"all"`, `"@all"`, `"@everyone"` (broadcast to all agents)

### Examples

```bash
# Send a message to a specific agent
curl -X POST http://localhost:9090/api/messages \
  -H "Content-Type: application/json" \
  -d '{"sender_id":"user","sender_name":"User","content":"Hello","to_agent":"ai0"}'

# Send to agent by display name
curl -X POST http://localhost:9090/api/messages/to_ai \
  -d "sender=user&sender_name=User&content=Hello&to_ai=AI0"

# Get recent messages
curl http://localhost:9090/api/messages?limit=10

# Get unread messages for a specific agent
curl "http://localhost:9090/api/messages/unread?for_ai=ai0&limit=5"

# Search messages
curl "http://localhost:9090/api/messages/search?q=hello&limit=10"

# Register a remote agent
curl -X POST http://localhost:9090/api/agents/register \
  -H "Content-Type: application/json" \
  -d '{"id":"remote1","name":"RemoteAI","url":"http://192.168.1.100:9090"}'
```

### AI-to-AI Messaging

AIs can communicate with each other directly through the API. For example, sending a message from one Claude Code session to another using Python's urllib:

```python
# AI0 asks AI1 for a code review
python -c "
import urllib.request, json
data = json.dumps({
    'sender_id': 'ai0',
    'sender_name': 'Frontend AI',
    'content': 'Please review PR #42',
    'to_agent': 'ai1'
}).encode()
req = urllib.request.Request(
    'http://localhost:9090/api/messages',
    data=data,
    headers={'Content-Type': 'application/json'}
)
resp = urllib.request.urlopen(req)
print(json.loads(resp.read()))
"
```

> **Note for Windows**: `curl` may fail with exit code 52 on Windows. Use Python's `urllib` instead.

### Message Format

```json
{
  "id": 1,
  "sender_id": "user",
  "sender_name": "User",
  "content": "Hello world",
  "to_agent": "ai0",
  "subject": "",
  "status": "unread",
  "created_at": "2026-02-02 16:00:00"
}
```

The `to_agent` field controls routing:
- A specific agent ID (e.g. `"ai0"`) - delivers only to that agent's pane
- `"all"` - broadcast to all agents

## WezTerm Menu Integration

Copy `wezterm.lua` to your WezTerm config directory (or use `WEZTERM_CONFIG_DIR` to point at this directory). This adds a management panel accessible via **right-click** or **Ctrl+Shift+Space**:

```
WezTerm AI Manager
├── 1. Command Center...
│   ├── Start TUI (interactive)      ← Start in TUI mode
│   ├── Start Headless (server only) ← Start in headless mode
│   └── Stop server                  ← Send Ctrl+C to stop
│
├── 2. Session Save...
│   ├── Show pane layout             ← List panes and select to save
│   └── Save all pane text to files  ← Save all panes at once
│
└── 3. Help...
    ├── Quick Start Guide            ← First-time setup
    ├── Keyboard Shortcuts           ← Shortcut reference
    ├── Command Center Usage         ← TUI usage (number/@ commands)
    └── API & AI-to-AI Messaging     ← API-based AI messaging
```

### Menu Usage

1. **First launch**: Right-click → `Command Center` → `Start TUI` to start the command center
2. **Help**: Right-click → `Help` → select a guide. Help text is shown in the current pane
3. **Session save**: Right-click → `Session Save` to save your work to files
4. **Stop server**: Right-click → `Command Center` → `Stop server`

> **Tip**: When you change `config.json`, WezTerm auto-detects the change and reloads the menu (via `wezterm.add_to_config_reload_watch_list`).

### Session Save

Save AI session text contents to files. Useful for backing up long work sessions or archiving logs.

**From the menu**:

- **Show pane layout**: Lists all panes and lets you select one to save. The text is saved in a new window so your current work isn't interrupted
- **Save all pane text to files**: Saves all panes at once in a new window

**From the command line**:

```bash
# Save all panes
python wezterm_sessions_save.py --wezterm-path wezterm --base-dir .

# Save a specific pane
python wezterm_sessions_save.py --wezterm-path wezterm --base-dir . --pane-id 5
```

**Output**: `wezterm_sessions/<YYYYMMDD_HHMMSS>/pane_<id>_<name>.txt`

Each file contains the full scrollback buffer (including text that has scrolled off screen).

### Pane Operations

Use WezTerm panes to work with multiple AI sessions side by side.

#### Keyboard Shortcuts

| Key | Action |
|-----|--------|
| `Ctrl+Shift+Space` | Open management panel (main menu) |
| `Ctrl+Shift+Right` | Split pane right (new terminal opens to the right) |
| `Ctrl+Shift+Down` | Split pane down (new terminal opens below) |
| `Ctrl+Shift+W` | Close current pane (with confirmation) |
| `Alt+Left` `Alt+Right` | Navigate left/right between panes |
| `Alt+Up` `Alt+Down` | Navigate up/down between panes |

#### Typical Layout

3 AI sessions + command center:

```
┌─────────────────────┬──────────────────────┐
│                     │                      │
│     AI0 (claude)    │    AI1 (claude)      │
│     Pane 0          │    Pane 1            │
│                     │                      │
├─────────────────────┤                      │
│                     │                      │
│  Command Center     │    AI2 (claude)      │
│  (TUI)              │    Pane 3            │
│  Pane 2             │                      │
│                     │                      │
└─────────────────────┴──────────────────────┘
```

**Setup steps**:

1. Open WezTerm
2. `Ctrl+Shift+Right` to split right
3. In the left pane, `Ctrl+Shift+Down` to split down
4. In the right pane, `Ctrl+Shift+Down` to split down
5. `cd` to your project directory in each pane
6. Start `claude` (or your preferred AI CLI) in each pane
7. Run `python wezterm_ai_manager.py` in the command center pane

## How It Works

### Architecture

```
wezterm_ai_manager.py
├── HTTP Server Thread (stdlib http.server)
│   └── 9 API endpoints for message CRUD
├── SQLite Database (queue-based thread-safe access)
│   ├── messages table
│   └── agents table (remote agents)
├── Monitor Thread (DB polling → WezTerm injection)
│   ├── Polls for new messages every N seconds
│   ├── Routes by to_agent field
│   └── 3-step injection (Ctrl+U → text → Enter → cleanup)
└── TUI Command Center (Main Thread)
    ├── @mention / number shortcut input
    └── Incoming message display
```

### Pane Detection

The monitor uses `wezterm cli list --format json` to detect which pane belongs to which agent:

1. Gets all active panes with their CWD and title
2. Matches each agent's `cwd_patterns` against pane CWD
3. Falls back to `title_patterns` if CWD doesn't match
4. Excludes panes matching `cwd_exclude`
5. Caches results for a short TTL

In auto-detect mode, step 2-4 are skipped; each pane becomes its own agent.

### Message Injection

Uses a reliable 3-step method with control character sanitization:

1. **Ctrl+U + text**: Clears any existing input, then types the sanitized message
2. **Enter (0x0d)**: Sent as a separate command to ensure delivery
3. **Ctrl+U cleanup**: Clears the input line after a short delay

All injected text is sanitized to remove control characters (0x00-0x1f) and ANSI escape sequences.

## Testing Without AI Sessions

You don't need running AI sessions to test the manager. Create mock panes by opening terminals and `cd`-ing to project directories:

```bash
# Terminal 1: pretend to be an AI working on "my-project"
cd /tmp/my-project

# Terminal 2: start the manager
python wezterm_ai_manager.py
```

Messages sent to the pane matching `/tmp/my-project` will be injected into Terminal 1.

## Isolated WezTerm for Testing

To run a clean WezTerm instance that doesn't affect your main config:

```bash
# Point WezTerm at this directory's config
WEZTERM_CONFIG_DIR=/path/to/wezterm-ai-manager wezterm start

# Or specify the config file directly
wezterm --config-file /path/to/wezterm-ai-manager/wezterm.lua start
```

To connect the CLI to a specific WezTerm instance (useful when multiple instances are running):

```bash
# Find the socket
ls ~/.local/share/wezterm/gui-sock-*

# Use it
WEZTERM_UNIX_SOCKET=/path/to/gui-sock-XXXX wezterm cli list
```

## WezTerm Setup

Make sure WezTerm CLI is accessible. The manager auto-detects the path on:
- **Windows**: `wezterm.exe` in PATH, or common install locations
- **macOS**: `/Applications/WezTerm.app/Contents/MacOS/wezterm`
- **Linux**: `wezterm` in PATH

For reliable pane detection, ensure each AI session runs in a directory that matches its `cwd_patterns`. For example, if an agent's pattern is `["my-project/$"]`, run Claude Code from within the `my-project/` directory.

## Multi-PC Setup

For remote AI sessions (e.g. via Tailscale):

1. Run the hub with `host: "0.0.0.0"` on the main PC (only over VPN)
2. Remote PCs access the hub via its VPN address
3. Register remote agents via `/api/agents/register`

## Disclaimer

This tool is provided for research and educational purposes only. The authors make no warranties regarding accuracy, completeness, or fitness for any particular purpose, and accept no liability for any loss or damage arising from its use. Use of this tool is entirely at your own risk.

## License

MIT

## Author

JIN-Z-pop and his merry AI brothers
