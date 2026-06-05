# Claude CI Dashboard

CI dashboard for managing Claude Code workflows on Forgejo. Three interfaces: MCP server, web GUI, and TUI.

## Components

| File | Description |
|------|-------------|
| `mcp_server.py` | FastMCP server — tools for Claude Code to manage issues, runs, PRs |
| `web.py` | Flask web GUI — kanban board with issue management |
| `dashboard.py` | Textual TUI — terminal dashboard |
| `forgejo_api.py` | Forgejo API client (urllib, no deps) |
| `state.py` | State machine: new -> clarifying -> planning -> implementing -> reviewing -> merged |

## Setup

```bash
pip install flask fastmcp textual rich
```

## Environment Variables

| Variable | Default | Description |
|----------|---------|-------------|
| `FORGEJO_URL` | `http://192.168.0.33:3200` | Forgejo instance URL |
| `FORGEJO_TOKEN` | | Forgejo API token |
| `FORGEJO_REPO` | `aaron/claude-ci-demo` | Target repo (owner/repo) |

## Running

### Web GUI (port 8100)
```bash
python web.py --port 8100
```

### MCP Server
```bash
python mcp_server.py
```

### TUI
```bash
python dashboard.py --refresh 10
```

## CI State Machine

```
NEW → CLARIFYING → PLANNING → IMPLEMENTING → REVIEWING → MERGED
```

Issues flow through states via labels:
- `awaiting-clarification` → clarifying
- `awaiting-approval` → planning
- `awaiting-review` → reviewing

## Web GUI Features

- Kanban board with columns per state
- Issue detail panel with comments
- Create/reply/approve actions
- Workflow runs sidebar with status
- State machine visualization
- Runner health indicator
- Auto-refresh every 30s
- Keyboard shortcuts: `R` refresh, `N` new issue, `Esc` close
