"""Claude CI Dashboard — Textual TUI app.

Run standalone: python dashboard.py [--refresh N]
Keys: j/k navigate, Enter detail, c create, r reply, a approve, R refresh, q quit
"""

import argparse
import sys
from datetime import datetime

from rich.text import Text
from textual import work
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical
from textual.reactive import reactive
from textual.widgets import Footer, Header, Static, ListView, ListItem, Label
from textual.worker import Worker, get_current_worker

from forgejo_api import ForgejoClient
from state import (
    get_state,
    render_state_machine,
    STATE_ORDER,
    STATE_COLORS,
    get_next_states,
)

try:
    from rich.markdown import Markdown
    HAS_MARKDOWN = True
except ImportError:
    HAS_MARKDOWN = False


class IssueItem(ListItem):
    """A single issue row in the issues list."""

    def __init__(self, issue: dict, labels_map: dict):
        super().__init__()
        self.issue = issue
        self.labels_map = labels_map

    def get_label_display(self):
        labels = self.issue.get("labels", [])
        if labels:
            name = labels[0].get("name", "") if isinstance(labels[0], dict) else labels[0]
            return f"[{name}]"
        return "[open]"

    def compose(self) -> ComposeResult:
        label = self.get_label_display()
        title = self.issue["title"]
        state = get_state(self.issue.get("labels", []))
        color = STATE_COLORS.get(state, "white")

        yield Label(Text.from_markup(f"[bold #{color}]{label}[/] #{self.issue['number']} {title}"))


class DashboardApp(App):
    """Claude CI Dashboard TUI."""

    TITLE = "Claude CI Dashboard"
    SUB_TITLE = ""
    CSS = """
    Screen {
        layout: vertical;
    }
    #stats-bar {
        height: 3;
        dock: top;
        padding: 0 1;
        background: $surface;
        border-bottom: solid $accent;
    }
    #main-content {
        height: 1fr;
        dock: top;
    }
    #left-panel {
        width: 60%;
        height: 100%;
    }
    #right-panel {
        width: 40%;
        height: 100%;
        border-left: solid $primary;
        padding: 0 1;
    }
    #bottom-panel {
        height: 1fr;
        dock: top;
        padding: 0 1;
        border-top: solid $accent;
    }
    #help-bar {
        height: 1;
        dock: bottom;
        padding: 0 1;
        background: $surface;
        border-top: solid $accent;
    }
    ListView {
        height: 1fr;
    }
    ListItem {
        padding: 0 1;
        height: 1;
    }
    .section-title {
        text-style: bold;
        margin-bottom: 0;
        width: 100%;
    }
    #issue-detail {
        padding: 0 1;
        overflow-y: auto;
        height: 100%;
    }
    #state-machine {
        padding: 0 1;
    }
    #run-list {
        padding: 0 1;
        overflow-y: auto;
    }
    """

    BINDINGS = [
        Binding("j", "cursor_down", "Down", show=False),
        Binding("k", "cursor_up", "Up", show=False),
        Binding("enter", "view_issue", "View issue"),
        Binding("c", "create_issue", "Create issue"),
        Binding("r", "reply_issue", "Reply"),
        Binding("a", "approve_issue", "Approve"),
        Binding("R", "refresh", "Refresh"),
        Binding("q", "quit", "Quit"),
        Binding("escape", "back_to_list", "Back"),
    ]

    refresh_interval: reactive[int] = reactive(10)
    _issues: list = []
    _runs: list = []
    _runners: list = []
    _labels_map: dict = {}
    _viewing_detail: bool = False

    def __init__(self, refresh=10, **kwargs):
        super().__init__(**kwargs)
        self.refresh_interval = refresh
        self.client = ForgejoClient()
        self.selected_issue = None

    def compose(self) -> ComposeResult:
        yield Header(show_clock=True)
        yield Static(id="stats-bar")
        with Horizontal(id="main-content"):
            with Vertical(id="left-panel"):
                yield Label("ISSUES", classes="section-title")
                yield ListView(id="issue-list")
            with Vertical(id="right-panel"):
                yield Label("STATE MACHINE", classes="section-title")
                yield Static(id="state-machine")
        with Vertical(id="bottom-panel"):
            yield Label("RECENT RUNS", classes="section-title")
            yield Static(id="run-list")
        yield Static(
            "[c] Create  [r] Reply  [a] Approve  [Enter] Detail  [R] Refresh  [q] Quit",
            id="help-bar",
        )
        yield Footer()

    def on_mount(self) -> None:
        self.set_interval(self.refresh_interval, self._auto_refresh)
        self._load_data()

    @work(thread=True)
    def _load_data(self):
        """Fetch all data from Forgejo."""
        try:
            self._issues = self.client.list_issues(state="all")
            runs_data = self.client.list_runs(limit=5)
            self._runs = runs_data if isinstance(runs_data, list) else runs_data.get("workflow_runs", [])
            self._runners = self.client.list_runners()

            # Build labels map
            try:
                labels = self.client.list_labels()
                self._labels_map = {l["id"]: l for l in labels if isinstance(l, dict)}
            except Exception:
                pass

            self.call_from_thread(self._update_ui)
        except Exception as e:
            self.call_from_thread(self._show_error, str(e))

    def _auto_refresh(self) -> None:
        if not self._viewing_detail:
            self._load_data()

    def _update_ui(self):
        """Update all UI elements with fresh data."""
        # Stats bar
        open_count = sum(1 for i in self._issues if i["state"] == "open")
        total = len(self._issues)
        runs_total = len(self._runs)
        failed = sum(1 for r in self._runs if r.get("status") == "failure")

        runner_info = ""
        if self._runners:
            r = self._runners[0]
            runner_info = f"Runner: {r.get('name', '?')} {'[green]*[/] idle' if r.get('status') == 'idle' else '[red]*[/] busy'}"

        stats_text = Text.from_markup(
            f"Repo: {self.client.repo}  |  Issues: [cyan]{open_count}[/] open / {total} total  |  Runs: {runs_total} ([red]{failed} failed[/])  |  {runner_info}"
        )
        self.query_one("#stats-bar", Static).update(stats_text)

        # Issue list — show open issues first
        issue_list = self.query_one("#issue-list", ListView)
        selected_idx = issue_list.index if issue_list.index else 0
        open_issues = [i for i in self._issues if i["state"] == "open"]
        await_save = issue_list.index is not None

        issue_list.clear()
        for issue in open_issues:
            item = IssueItem(issue, self._labels_map)
            issue_list.append(item)

        # Restore selection
        if issue_list.children and selected_idx < len(issue_list.children):
            issue_list.index = selected_idx

        # State machine
        if open_issues:
            state = get_state(open_issues[0].get("labels", []))
            sm_text = render_state_machine(state)
        else:
            sm_text = "  (no open issues)"
        self.query_one("#state-machine", Static).update(sm_text)

        # Recent runs
        run_lines = []
        for run in self._runs[:5]:
            status = run.get("status", "unknown")
            icon = {"success": "[green]ok[/]", "failure": "[red]FAIL[/]", "running": "[yellow]...[/]"}.get(status, "[dim]?[/]")
            title = run.get("title", "")[:70]
            run_lines.append(f"{icon} #{run['id']} {title}")
        self.query_one("#run-list", Static).update("\n".join(run_lines) if run_lines else "  No recent runs")

    def _show_error(self, error: str):
        self.query_one("#stats-bar", Static).update(Text.from_markup(f"[red]Error: {error}[/]"))

    def action_refresh(self):
        self._load_data()

    def action_back_to_list(self):
        if self._viewing_detail:
            self._viewing_detail = False
            self.sub_title = ""
            self._show_issue_list()

    def _show_issue_list(self):
        left = self.query_one("#left-panel", Vertical)
        left.remove_children()
        left.mount(Label("ISSUES", classes="section-title"))
        left.mount(ListView(id="issue-list"))

        issue_list = self.query_one("#issue-list", ListView)
        open_issues = [i for i in self._issues if i["state"] == "open"]
        for issue in open_issues:
            item = IssueItem(issue, self._labels_map)
            issue_list.append(item)

    def action_view_issue(self) -> None:
        if self._viewing_detail:
            return
        issue_list = self.query_one("#issue-list", ListView)
        if not issue_list.children:
            return
        idx = issue_list.index or 0
        if idx >= len(issue_list.children):
            return

        item = issue_list.children[idx]
        issue = item.issue
        self.selected_issue = issue
        self._viewing_detail = True
        self.sub_title = f"#{issue['number']} {issue['title']}"

        # Show detail in left panel
        left = self.query_one("#left-panel", Vertical)
        left.remove_children()

        state = get_state(issue.get("labels", []))
        color = STATE_COLORS.get(state, "white")
        left.mount(Label(f"[bold #{color}]#{issue['number']}[/] {issue['title']}", classes="section-title"))

        body = issue.get("body", "(no body)")
        if HAS_MARKDOWN:
            left.mount(Static(Markdown(body), id="issue-detail"))
        else:
            left.mount(Static(body, id="issue-detail"))

        # Update state machine to highlight this issue's state
        sm_text = render_state_machine(state)
        self.query_one("#state-machine", Static).update(sm_text)

        # Show comments
        self._load_comments(issue["number"])

    @work(thread=True)
    def _load_comments(self, issue_number):
        try:
            comments = self.client.list_comments(issue_number)
            self.call_from_thread(self._show_comments, comments)
        except Exception:
            pass

    def _show_comments(self, comments):
        if not self._viewing_detail:
            return
        left = self.query_one("#left-panel", Vertical)
        if not comments:
            left.mount(Label("[dim]No comments[/]"))
            return
        left.mount(Label(f"COMMENTS ({len(comments)})", classes="section-title"))
        for c in comments[:10]:
            author = c.get("user", {}).get("login", "?")
            body = c.get("body", "")[:200]
            left.mount(Label(f"[bold]@{author}[/]: {body}"))

    def action_create_issue(self) -> None:
        """Push a modal to create an issue."""
        self.push_screen(CreateIssueScreen(self.client))

    def action_reply_issue(self) -> None:
        if not self._viewing_detail or not self.selected_issue:
            return
        self.push_screen(ReplyScreen(self.client, self.selected_issue["number"]))

    def action_approve_issue(self) -> None:
        issue_number = None
        if self._viewing_detail and self.selected_issue:
            issue_number = self.selected_issue["number"]
        else:
            issue_list = self.query_one("#issue-list", ListView)
            if issue_list.children:
                idx = issue_list.index or 0
                if idx < len(issue_list.children):
                    issue_number = issue_list.children[idx].issue["number"]

        if not issue_number:
            self.notify("No issue selected")
            return

        try:
            self.client.comment_on_issue(issue_number, "approved")
            self.client.set_label(issue_number, "awaiting-approval")
            self.notify(f"Approved #{issue_number}")
            self._viewing_detail = False
            self._load_data()
            self._show_issue_list()
        except Exception as e:
            self.notify(f"Error: {e}", severity="error")


class CreateIssueScreen(App):
    """Modal screen for creating an issue."""

    def __init__(self, client, **kwargs):
        super().__init__(**kwargs)
        self.client = client

    def compose(self) -> ComposeResult:
        yield Label("Create Issue", classes="section-title")
        yield Label("Enter title (empty to cancel):")
        # We'll use a simple approach since we can't use Input widget easily
        # Just prompt and use python input

    def on_mount(self):
        # Use stdin for title and body
        try:
            title = input("\nIssue title (empty to cancel): ").strip()
            if not title:
                self.exit()
                return
            print("\nEnter issue body (Ctrl+D / Ctrl+Z to finish):")
            body_lines = []
            try:
                while True:
                    line = input()
                    body_lines.append(line)
            except EOFError:
                pass
            body = "\n".join(body_lines).strip() or title

            result = self.client.create_issue(title, body)
            print(f"\nCreated #{result['number']}: {result['title']}")
        except Exception as e:
            print(f"Error: {e}")
        self.exit()


class ReplyScreen(App):
    """Modal screen for replying to an issue."""

    def __init__(self, client, issue_number, **kwargs):
        super().__init__(**kwargs)
        self.client = client
        self.issue_number = issue_number

    def compose(self) -> ComposeResult:
        yield Label(f"Reply to #{self.issue_number}", classes="section-title")

    def on_mount(self):
        try:
            print(f"\nComment on #{self.issue_number} (empty to cancel):")
            body_lines = []
            try:
                while True:
                    line = input()
                    body_lines.append(line)
            except EOFError:
                pass
            body = "\n".join(body_lines).strip()
            if not body:
                self.exit()
                return

            self.client.comment_on_issue(self.issue_number, body)
            print(f"\nCommented on #{self.issue_number}")
        except Exception as e:
            print(f"Error: {e}")
        self.exit()


def main():
    parser = argparse.ArgumentParser(description="Claude CI Dashboard")
    parser.add_argument("--refresh", type=int, default=10, help="Auto-refresh interval in seconds (default: 10)")
    args = parser.parse_args()

    app = DashboardApp(refresh=args.refresh)
    app.run()


if __name__ == "__main__":
    main()
