"""State machine model for Chook Unblocker workflow.

States: new -> analyzing -> decided -> resolved
The chook picks up blocked issues, analyzes blockers, posts decisions, and resolves them.
"""

STATE_ORDER = ["new", "analyzing", "decided", "resolved"]

LABEL_TO_STATE = {
    "blocked": "analyzing",
    "analyzing": "analyzing",
    "decided": "decided",
    "resolved": "resolved",
    "approved": "resolved",
    "skip": "resolved",
    "duplicate": "resolved",
    "wontfix": "resolved",
    "merged": "resolved",
}

STATE_COLORS = {
    "new": "cyan",
    "analyzing": "yellow",
    "decided": "blue",
    "resolved": "green",
}

TRANSITIONS = {
    "new": ["analyzing"],
    "analyzing": ["decided"],
    "decided": ["resolved"],
    "resolved": [],
    "closed": [],
    "unknown": ["new", "analyzing"],
}


def get_state(labels):
    """Extract state from issue labels list."""
    label_names = [l.get("name", "") if isinstance(l, dict) else l for l in labels]
    for label, state in LABEL_TO_STATE.items():
        if label in label_names:
            return state
    if "closed" in label_names or "resolved" in label_names:
        return "resolved"
    return "new"


def get_next_states(current_state):
    """Return possible next states from current state."""
    return TRANSITIONS.get(current_state, [])


def render_state_machine(current_state):
    """Render ASCII state machine diagram with current state highlighted."""
    lines = []
    for i, state in enumerate(STATE_ORDER):
        is_current = state == current_state
        marker = " >>> " if is_current else "     "
        name = state.upper()

        if is_current:
            lines.append(f"  {marker}[{name}]")
        else:
            lines.append(f"  {marker}[{name}]")

        if i < len(STATE_ORDER) - 1:
            lines.append(f"       |")

    return "\n".join(lines)


def format_issue_state(issue):
    """Get formatted state string for an issue."""
    labels = issue.get("labels", [])
    state = get_state(labels)
    label_names = [l.get("name", "") if isinstance(l, dict) else l for l in labels]
    state_labels = [n for n in label_names if n in LABEL_TO_STATE]
    if state_labels:
        return f"[{state_labels[0]}]"
    return "[open]"
