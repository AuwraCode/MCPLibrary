# MCP Servers

A personal library of standalone Python MCP (Model Context Protocol) servers.
Each server runs via **stdio transport** and is independently deployable.
New servers can be added in minutes using the template in `new-server-template/`.

---

## Servers

| Directory | Description |
|---|---|
| [`project-memory/`](#project-memory) | Persistent per-project memory across Claude Code sessions (decisions, notes, todos, key files) |
| [`cost-tracker/`](#cost-tracker) | Tracks Claude API token usage and cost by project, with USD + PLN breakdowns |
| [`new-server-template/`](#new-server-template) | Boilerplate for adding a new server — copy, rename, fill in tools |

---

## Install everything

```bash
# 1. Install shared Python dependencies
bash ~/Documents/MCP/install.sh

# 2. Register all servers with Claude Code (user scope)
bash ~/Documents/MCP/add-to-claude.sh --apply
```

That's it. Both steps are idempotent — safe to re-run after adding new servers.

---

## Verify all servers work

```bash
# Health check: import test + Claude Code registration status
bash ~/Documents/MCP/health-check.sh

# Live connectivity check via Claude Code CLI
claude mcp list
```

---

## Server details

### `project-memory/`

Stores structured context for each of your projects in `~/.claude-memory.json`.
Use it to carry decisions, notes, and todos across Claude Code sessions.

**Tools:**

| Tool | What it does |
|---|---|
| `get_project_context(project)` | Returns full context; returns empty template for new projects |
| `update_project(project, ...)` | Appends decisions/notes/key_files, replaces todo list |
| `list_projects()` | Summary of all projects with last-session date and open todo count |
| `add_todo(project, item)` | Adds a single todo without touching existing items |
| `complete_todo(project, item)` | Moves item to completed[] with date |

**Storage:** `~/.claude-memory.json`

---

### `cost-tracker/`

Logs every Claude API call with token counts and cost. Persists in `~/.claude-costs.json`.
Pricing is sourced from official Anthropic docs (verified 2026-04-09).

**Supported models:**

| Model | Input | Output |
|---|---|---|
| `claude-haiku-4-5` | $1.00/MTok | $5.00/MTok |
| `claude-sonnet-4-6` | $3.00/MTok | $15.00/MTok |
| `claude-opus-4-6` | $5.00/MTok | $25.00/MTok |

**Tools:**

| Tool | What it does |
|---|---|
| `log_usage(project, model, input_tokens, output_tokens)` | Calculates and records cost for one API call |
| `get_monthly_summary()` | This month's total spend, broken down by project and model |
| `get_project_costs(project)` | Full cost history for one project |
| `get_daily_spend(days=7)` | Day-by-day spend table for the last N days |

**Storage:** `~/.claude-costs.json`
**Currency:** USD and PLN (1 USD = 3.65 PLN — update `USD_TO_PLN` in `server.py` if needed)

---

### `new-server-template/`

A ready-to-use scaffold for a new MCP server. See [Adding a new server](#adding-a-new-server) below.

---

## Adding a new server

### Step-by-step

**1. Copy the template**
```bash
cp -r ~/Documents/MCP/new-server-template/ ~/Documents/MCP/my-server/
```

**2. Edit `my-server/server.py`**
- Change the server name in `Server("my-server")`
- Add your tools inside `list_tools()` — one `Tool(...)` entry per tool
- Add matching handler functions (`_tool_<name>(...)`)
- Wire each handler into the `call_tool()` dispatcher

**3. Edit `my-server/.env.example`**
Add any environment variables your server needs.

**4. Test the import**
```bash
bash ~/Documents/MCP/health-check.sh
```

**5. Register with Claude Code**
```bash
bash ~/Documents/MCP/add-to-claude.sh --apply
```

**6. Update this README**
Add a row to the [Servers table](#servers) and a detail section.

### Template structure

```
my-server/
├── server.py        # MCP server — fill in list_tools() and call_tool()
└── .env.example     # Document required environment variables here
```

### Extra dependencies

If your server needs packages beyond `mcp` and `python-dotenv`, add a
`my-server/requirements.txt` and run `pip install -r my-server/requirements.txt`.
Document this in the server's detail section above.

---

## Scripts

| Script | Purpose |
|---|---|
| `install.sh` | `pip install -r requirements.txt` for shared deps |
| `add-to-claude.sh` | Detects new servers and registers them with Claude Code |
| `health-check.sh` | Import-tests every server and shows registration status |

```bash
# Dry-run: show what add-to-claude would register (no changes)
bash add-to-claude.sh

# Actually register all unregistered servers
bash add-to-claude.sh --apply

# Register at project scope instead of user scope
bash add-to-claude.sh --apply --scope=project
```

---

## Project layout

```
MCP/
├── README.md                   # This file
├── requirements.txt            # Shared pip deps: mcp, python-dotenv
├── install.sh                  # pip install shared deps
├── add-to-claude.sh            # Register new servers with Claude Code
├── health-check.sh             # Import test + registration status
│
├── project-memory/             # Persistent project context
│   ├── server.py
│   ├── test.py
│   └── .env.example
│
├── cost-tracker/               # Claude API cost tracking
│   ├── server.py
│   └── .env.example
│
└── new-server-template/        # Boilerplate for new servers
    ├── server.py
    └── .env.example
```

---

## Requirements

- Python 3.11+
- `pip` in your environment
- Claude Code CLI (`claude`) for registration and `mcp list`
