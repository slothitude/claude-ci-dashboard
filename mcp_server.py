"""Claude CI Dashboard — FastMCP server for Claude Code control.

Tools to interact with the Claude CI workflow on Forgejo.
"""

import os
import sys
from datetime import datetime

from fastmcp import FastMCP

from forgejo_api import ForgejoClient
from state import get_state, render_state_machine, format_issue_state, STATE_ORDER

mcp = FastMCP("claude-ci-dashboard")

client = ForgejoClient()


def _ago(timestamp_str):
    """Format a timestamp as relative time."""
    if not timestamp_str:
        return "unknown"
    try:
        ts = datetime.fromisoformat(timestamp_str.replace("Z", "+00:00"))
        from datetime import timezone
        delta = datetime.now(timezone.utc) - ts
        mins = int(delta.total_seconds() / 60)
        if mins < 1:
            return "just now"
        if mins < 60:
            return f"{mins}m ago"
        hours = mins // 60
        if hours < 24:
            return f"{hours}h ago"
        return f"{mins // 1440}d ago"
    except Exception:
        return timestamp_str[:16]


def _status_icon(status):
    icons = {"success": "ok", "failure": "FAIL", "running": "...", "queued": "queue", "unknown": "??"}
    return icons.get(status or "unknown", "??")


@mcp.tool()
def ci_dashboard() -> str:
    """Full CI dashboard summary: issues, runs, runner status."""
    issues = client.list_issues(state="all")
    runs_data = client.list_runs(limit=5)
    runners = client.list_runners()

    # Stats
    open_count = sum(1 for i in issues if i["state"] == "open")
    closed_count = sum(1 for i in issues if i["state"] == "closed")
    total = len(issues)

    # Group issues by state
    state_groups = {}
    for issue in issues:
        if issue["state"] == "closed":
            continue
        st = get_state(issue.get("labels", []))
        state_groups.setdefault(st, []).append(issue)

    lines = []
    lines.append(f"## Claude CI Dashboard — {client.repo}")
    lines.append(f"Issues: {open_count} open / {closed_count} closed / {total} total")
    lines.append("")

    # State summary
    for state in STATE_ORDER:
        group = state_groups.get(state, [])
        if not group:
            continue
        label = state.upper()
        lines.append(f"### {label} ({len(group)})")
        for issue in group:
            lines.append(f"  #{issue['number']} {issue['title']}")
        lines.append("")

    # Recent runs
    lines.append("### Recent Runs")
    runs = runs_data if isinstance(runs_data, list) else runs_data.get("workflow_runs", [])
    if not runs:
        lines.append("  No recent runs")
    for run in runs[:5]:
        icon = _status_icon(run.get("status"))
        title = run.get("title", "").replace(" - issue_comment", "").replace(" - issues", "")[:60]
        lines.append(f"  #{run['id']} [{icon}] {title} — {_ago(run.get('updated', run.get('stopped', '')))}")
    lines.append("")

    # Runner status
    lines.append("### Runners")
    if not runners:
        lines.append("  No runners registered")
    for runner in runners:
        status = runner.get("status", "unknown")
        lines.append(f"  {runner.get('name', '?')} — {status}")
    lines.append("")

    return "\n".join(lines)


@mcp.tool()
def ci_create_issue(title: str, body: str) -> str:
    """Create a new issue in the Claude CI repo.

    Args:
        title: Issue title
        body: Issue body (markdown)
    """
    result = client.create_issue(title, body)
    return f"Created issue #{result['number']}: {result['title']}"


@mcp.tool()
def ci_list_issues(state: str = "open") -> str:
    """List issues with their state labels.

    Args:
        state: Filter by state — "open", "closed", or "all"
    """
    issues = client.list_issues(state=state)
    lines = [f"## Issues ({state}) — {len(issues)} total", ""]
    for issue in issues:
        st = format_issue_state(issue)
        lines.append(f"#{issue['number']} {st} {issue['title']}")
    return "\n".join(lines)


@mcp.tool()
def ci_get_issue(number: int) -> str:
    """Get issue details including comments.

    Args:
        number: Issue number
    """
    issue = client.get_issue(number)
    comments = client.list_comments(number)

    lines = []
    lines.append(f"## #{issue['number']} {issue['title']}")
    lines.append(f"State: {issue['state']} | Created: {_ago(issue.get('created_at', ''))}")
    st = format_issue_state(issue)
    lines.append(f"CI State: {st}")
    lines.append("")
    lines.append(issue.get("body", "(no body)"))
    lines.append("")

    if comments:
        lines.append(f"### Comments ({len(comments)})")
        for c in comments:
            author = c.get("user", {}).get("login", "?")
            body = c.get("body", "")
            # Truncate long body
            if len(body) > 500:
                body = body[:500] + "..."
            lines.append(f"**@{author}** — {_ago(c.get('created_at', ''))}:")
            lines.append(body)
            lines.append("")

    return "\n".join(lines)


@mcp.tool()
def ci_reply(number: int, body: str) -> str:
    """Comment on an issue.

    Args:
        number: Issue number
        body: Comment body (markdown)
    """
    result = client.comment_on_issue(number, body)
    return f"Commented on #{number} — comment id {result.get('id', '?')}"


@mcp.tool()
def ci_approve(number: int) -> str:
    """Approve an issue — adds 'approved' comment and sets awaiting-approval label.

    Args:
        number: Issue number
    """
    issue = client.get_issue(number)
    # Comment "approved"
    client.comment_on_issue(number, "approved")
    # Set label to awaiting-approval
    client.set_label(number, "awaiting-approval")
    return f"Approved #{number} — set label to awaiting-approval, workflow should trigger"


@mcp.tool()
def ci_list_runs(limit: int = 5) -> str:
    """List recent workflow runs.

    Args:
        limit: Number of runs to return (default 5)
    """
    runs_data = client.list_runs(limit=limit)
    runs = runs_data if isinstance(runs_data, list) else runs_data.get("workflow_runs", [])
    lines = [f"## Recent Runs ({len(runs)})", ""]
    for run in runs[:limit]:
        icon = _status_icon(run.get("status"))
        title = run.get("title", "")[:80]
        lines.append(f"#{run['id']} [{icon}] {title}")
        lines.append(f"  Status: {run.get('status')} | Event: {run.get('trigger_event', run.get('event'))} | {_ago(run.get('updated', run.get('stopped', '')))}")
        lines.append("")
    return "\n".join(lines)


@mcp.tool()
def ci_runner_status() -> str:
    """Check runner health and status."""
    runners = client.list_runners()
    lines = ["## Runner Status", ""]
    if not runners:
        lines.append("No runners registered")
    for runner in runners:
        name = runner.get("name", "?")
        status = runner.get("status", "unknown")
        version = runner.get("version", "?")
        labels = ", ".join(runner.get("labels", []))
        lines.append(f"**{name}** — {status} (v{version}, labels: {labels})")
    return "\n".join(lines)


@mcp.tool()
def ci_list_pulls(state: str = "open") -> str:
    """List pull requests.

    Args:
        state: Filter by state — "open", "closed", or "all"
    """
    pulls = client.list_pulls(state=state)
    lines = [f"## Pull Requests ({state}) — {len(pulls)}", ""]
    for pr in pulls:
        lines.append(f"#{pr['number']} [{pr['state']}] {pr['title']}")
        head = pr.get("head", {}).get("label", "?")
        lines.append(f"  Branch: {head} | Updated: {_ago(pr.get('updated_at', ''))}")
    return "\n".join(lines)


@mcp.tool()
def ci_get_pull(number: int) -> str:
    """Get pull request details.

    Args:
        number: PR number
    """
    pr = client.get_pull(number)
    lines = []
    lines.append(f"## PR #{pr['number']} {pr['title']}")
    lines.append(f"State: {pr['state']} | Mergeable: {pr.get('mergeable', '?')}")
    lines.append(f"Head: {pr.get('head', {}).get('label', '?')} → Base: {pr.get('base', {}).get('label', '?')}")
    lines.append("")
    lines.append(pr.get("body", "(no body)"))
    return "\n".join(lines)


if __name__ == "__main__":
    mcp.run()
