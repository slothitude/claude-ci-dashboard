"""State machine model for Claude CI workflow.

States: new → clarifying → planning → implementing → reviewing → merged
Each issue has one state label at a time.
"""

STATES = [
    "new",
    "awaiting-clarification",
    "awaiting-approval",
    "awaiting-review",
]

# Map labels to display states
LABEL_TO_STATE = {
    "awaiting-clarification": "clarifying",
    "awaiting-approval": "planning",
    "awaiting-review": "reviewing",
}

STATE_ORDER = ["new", "clarifying", "planning", "implementing", "reviewing", "merged"]

STATE_COLORS = {
    "new": "cyan",
    "clarifying": "yellow",
    "planning": "blue",
    "implementing": "magenta",
    "reviewing": "green",
    "merged": "bold green",
}

TRANSITIONS = {
    "new": ["clarifying", "planning"],
    "clarifying": ["planning", "new"],
    "planning": ["implementing", "clarifying"],
    "implementing": ["reviewing"],
    "reviewing": ["merged", "implementing"],
    "merged": [],
}


def get_state(labels):
    """Extract state from issue labels list."""
    label_names = [l.get("name", "") if isinstance(l, dict) else l for l in labels]
    for label, state in LABEL_TO_STATE.items():
        if label in label_names:
            return state
    if "awaiting-approval" in label_names:
        return "planning"
    if "awaiting-clarification" in label_names:
        return "clarifying"
    if "awaiting-review" in label_names:
        return "reviewing"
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
        color = STATE_COLORS.get(state, "white")
        name = state.upper()

        if is_current:
            lines.append(f"  {marker}[{name}]")
        else:
            lines.append(f"  {marker}[{name}]")

        if i < len(STATE_ORDER) - 1:
            next_s = STATE_ORDER[i + 1]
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
