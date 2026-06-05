"""Claude CI Dashboard — Chook Unblocker — Flask web GUI.

Run: python web.py [--port 8100] [--debug]
Opens http://localhost:8100
"""

import argparse
import json
from datetime import datetime, timezone

from flask import Flask, jsonify, request, render_template_string

from forgejo_api import ForgejoClient
from state import get_state, get_next_states, STATE_ORDER, STATE_COLORS, LABEL_TO_STATE

app = Flask(__name__)
client = ForgejoClient()

# --- Helpers ---

def _ago(timestamp_str):
    if not timestamp_str:
        return "unknown"
    try:
        ts = datetime.fromisoformat(timestamp_str.replace("Z", "+00:00"))
        delta = datetime.now(timezone.utc) - ts
        mins = int(delta.total_seconds() / 60)
        if mins < 1:
            return "just now"
        if mins < 60:
            return f"{mins}m ago"
        hours = mins // 60
        if hours < 24:
            return f"{hours}h ago"
        days = mins // 1440
        if days < 30:
            return f"{days}d ago"
        return timestamp_str[:10]
    except Exception:
        return timestamp_str[:16]


def _enrich_issue(issue):
    """Add computed fields to an issue dict."""
    labels = issue.get("labels", [])
    label_names = [l.get("name", "") if isinstance(l, dict) else l for l in labels]
    state = get_state(labels)
    state_label = None
    for ln in label_names:
        if ln in LABEL_TO_STATE:
            state_label = ln
            break
    return {
        **issue,
        "ci_state": state,
        "ci_state_label": state_label,
        "ci_state_color": STATE_COLORS.get(state, "gray"),
        "ci_next_states": get_next_states(state),
        "label_names": label_names,
        "age": _ago(issue.get("created_at", "")),
    }


def _enrich_run(run):
    status = run.get("status", "unknown")
    conclusion = run.get("conclusion", "")
    if conclusion:
        status = conclusion
    return {
        **run,
        "age": _ago(run.get("updated", run.get("stopped", ""))),
        "short_title": run.get("title", "")[:80],
    }


# --- API Routes ---

@app.route("/api/issues")
def api_issues():
    state_filter = request.args.get("state", "all")
    try:
        issues = client.list_issues(state=state_filter)
    except Exception as e:
        return jsonify({"error": str(e)}), 500
    enriched = [_enrich_issue(i) for i in issues]
    return jsonify(enriched)


@app.route("/api/issues/<int:number>")
def api_issue_detail(number):
    try:
        issue = client.get_issue(number)
        comments = client.list_comments(number)
    except Exception as e:
        return jsonify({"error": str(e)}), 500
    return jsonify({
        "issue": _enrich_issue(issue),
        "comments": comments,
    })


@app.route("/api/issues", methods=["POST"])
def api_create_issue():
    data = request.get_json()
    if not data or not data.get("title"):
        return jsonify({"error": "title required"}), 400
    try:
        result = client.create_issue(data["title"], data.get("body", ""))
        return jsonify(_enrich_issue(result)), 201
    except Exception as e:
        return jsonify({"error": str(e)}), 500


@app.route("/api/issues/<int:number>/comment", methods=["POST"])
def api_comment(number):
    data = request.get_json()
    if not data or not data.get("body"):
        return jsonify({"error": "body required"}), 400
    try:
        result = client.comment_on_issue(number, data["body"])
        return jsonify(result), 201
    except Exception as e:
        return jsonify({"error": str(e)}), 500


@app.route("/api/issues/<int:number>/approve", methods=["POST"])
def api_approve(number):
    try:
        client.comment_on_issue(number, "resolved")
        client.set_label(number, "resolved")
        issue = client.get_issue(number)
        return jsonify(_enrich_issue(issue))
    except Exception as e:
        return jsonify({"error": str(e)}), 500


@app.route("/api/issues/<int:number>/label", methods=["POST"])
def api_set_label(number):
    data = request.get_json()
    if not data or not data.get("label"):
        return jsonify({"error": "label required"}), 400
    try:
        client.set_label(number, data["label"])
        issue = client.get_issue(number)
        return jsonify(_enrich_issue(issue))
    except Exception as e:
        return jsonify({"error": str(e)}), 500


@app.route("/api/runs")
def api_runs():
    limit = request.args.get("limit", 10, type=int)
    try:
        runs_data = client.list_runs(limit=limit)
        runs = runs_data if isinstance(runs_data, list) else runs_data.get("workflow_runs", [])
    except Exception as e:
        return jsonify({"error": str(e)}), 500
    return jsonify([_enrich_run(r) for r in runs[:limit]])


@app.route("/api/runners")
def api_runners():
    try:
        runners = client.list_runners()
    except Exception as e:
        return jsonify({"error": str(e)}), 500
    return jsonify(runners)


@app.route("/api/labels")
def api_labels():
    try:
        labels = client.list_labels()
    except Exception as e:
        return jsonify({"error": str(e)}), 500
    return jsonify(labels)


@app.route("/api/stats")
def api_stats():
    try:
        issues = client.list_issues(state="all")
        runs_data = client.list_runs(limit=5)
        runs = runs_data if isinstance(runs_data, list) else runs_data.get("workflow_runs", [])
        runners = client.list_runners()
    except Exception as e:
        return jsonify({"error": str(e)}), 500

    open_issues = [i for i in issues if i["state"] == "open"]
    closed_issues = [i for i in issues if i["state"] == "closed"]

    state_counts = {}
    for i in open_issues:
        st = get_state(i.get("labels", []))
        state_counts[st] = state_counts.get(st, 0) + 1

    return jsonify({
        "repo": client.repo,
        "total_issues": len(issues),
        "open_issues": len(open_issues),
        "closed_issues": len(closed_issues),
        "state_counts": state_counts,
        "total_runs": len(runs),
        "failed_runs": sum(1 for r in runs if r.get("status") == "failure" or r.get("conclusion") == "failure"),
        "runners": runners,
    })


# --- HTML Template ---

DASHBOARD_HTML = r"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>Claude CI Dashboard — Chook Unblocker</title>
<style>
  :root {
    --bg: #0f1117;
    --surface: #161822;
    --surface2: #1e2030;
    --border: #2a2d3e;
    --text: #c9d1d9;
    --text-dim: #6e7681;
    --accent: #58a6ff;
    --cyan: #06b6d4;
    --yellow: #eab308;
    --blue: #3b82f6;
    --magenta: #d946ef;
    --green: #22c55e;
    --green-bold: #16a34a;
    --red: #ef4444;
    --orange: #f97316;
    --gray: #6b7280;
  }
  * { margin: 0; padding: 0; box-sizing: border-box; }
  body { font-family: 'Segoe UI', system-ui, -apple-system, sans-serif; background: var(--bg); color: var(--text); overflow-x: hidden; }

  /* Header */
  .header { background: var(--surface); border-bottom: 1px solid var(--border); padding: 12px 24px; display: flex; align-items: center; gap: 16px; position: sticky; top: 0; z-index: 100; }
  .header h1 { font-size: 18px; font-weight: 700; color: #fff; flex-shrink: 0; }
  .header h1 span { color: var(--accent); }
  .header .repo-badge { background: var(--surface2); padding: 4px 12px; border-radius: 20px; font-size: 13px; color: var(--text-dim); border: 1px solid var(--border); }
  .stats-bar { display: flex; gap: 16px; margin-left: auto; align-items: center; flex-wrap: wrap; }
  .stat { font-size: 13px; display: flex; align-items: center; gap: 6px; }
  .stat .num { font-weight: 700; font-size: 16px; }
  .stat.open .num { color: var(--cyan); }
  .stat.closed .num { color: var(--green); }
  .stat.runs .num { color: var(--blue); }
  .stat.failed .num { color: var(--red); }
  .runner-dot { width: 8px; height: 8px; border-radius: 50%; display: inline-block; }
  .runner-dot.online { background: var(--green); box-shadow: 0 0 6px var(--green); }
  .runner-dot.offline { background: var(--red); }
  .runner-dot.busy { background: var(--yellow); box-shadow: 0 0 6px var(--yellow); }
  .btn { padding: 6px 14px; border-radius: 6px; border: 1px solid var(--border); background: var(--surface2); color: var(--text); cursor: pointer; font-size: 13px; transition: all 0.15s; }
  .btn:hover { background: var(--border); border-color: var(--accent); }
  .btn-primary { background: var(--accent); color: #000; border-color: var(--accent); font-weight: 600; }
  .btn-primary:hover { background: #79b8ff; }
  .btn-danger { background: var(--red); color: #fff; border-color: var(--red); }
  .btn-danger:hover { background: #dc2626; }
  .btn-sm { padding: 3px 10px; font-size: 12px; }

  /* Main layout */
  .main { display: flex; height: calc(100vh - 53px); }
  .kanban { flex: 1; overflow-x: auto; overflow-y: hidden; display: flex; padding: 16px; gap: 12px; }
  .column { min-width: 220px; width: 220px; flex-shrink: 0; display: flex; flex-direction: column; max-height: 100%; }
  .column-header { padding: 8px 12px; font-size: 12px; font-weight: 700; text-transform: uppercase; letter-spacing: 0.5px; display: flex; align-items: center; gap: 8px; border-radius: 8px 8px 0 0; flex-shrink: 0; }
  .column-header .count { background: rgba(255,255,255,0.15); padding: 1px 8px; border-radius: 10px; font-size: 11px; }
  .column-body { flex: 1; overflow-y: auto; background: var(--surface); border-radius: 0 0 8px 8px; border: 1px solid var(--border); border-top: none; padding: 8px; display: flex; flex-direction: column; gap: 8px; }
  .column-body::-webkit-scrollbar { width: 4px; }
  .column-body::-webkit-scrollbar-track { background: transparent; }
  .column-body::-webkit-scrollbar-thumb { background: var(--border); border-radius: 2px; }

  /* State column colors */
  .col-new .column-header { background: rgba(6,182,212,0.15); color: var(--cyan); }
  .col-new .column-body { border-color: rgba(6,182,212,0.2); }
  .col-analyzing .column-header { background: rgba(234,179,8,0.15); color: var(--yellow); }
  .col-analyzing .column-body { border-color: rgba(234,179,8,0.2); }
  .col-decided .column-header { background: rgba(59,130,246,0.15); color: var(--blue); }
  .col-decided .column-body { border-color: rgba(59,130,246,0.2); }
  .col-resolved .column-header { background: rgba(34,197,94,0.15); color: var(--green); }
  .col-resolved .column-body { border-color: rgba(34,197,94,0.2); }

  /* Cards */
  .card { background: var(--surface2); border: 1px solid var(--border); border-radius: 6px; padding: 10px 12px; cursor: pointer; transition: all 0.15s; position: relative; }
  .card:hover { border-color: var(--accent); transform: translateY(-1px); box-shadow: 0 4px 12px rgba(0,0,0,0.3); }
  .card.active { border-color: var(--accent); box-shadow: 0 0 0 1px var(--accent); }
  .card .card-num { font-size: 11px; color: var(--text-dim); font-weight: 600; }
  .card .card-title { font-size: 13px; font-weight: 500; margin-top: 4px; line-height: 1.4; }
  .card .card-meta { font-size: 11px; color: var(--text-dim); margin-top: 6px; display: flex; justify-content: space-between; align-items: center; }
  .card .card-label { font-size: 10px; padding: 1px 6px; border-radius: 3px; background: rgba(255,255,255,0.1); }

  /* Detail panel */
  .detail-panel { width: 0; overflow: hidden; background: var(--surface); border-left: 1px solid var(--border); transition: width 0.25s ease; flex-shrink: 0; display: flex; flex-direction: column; }
  .detail-panel.open { width: 480px; }
  .detail-header { padding: 16px 20px; border-bottom: 1px solid var(--border); display: flex; align-items: flex-start; gap: 12px; flex-shrink: 0; }
  .detail-header h2 { font-size: 16px; font-weight: 700; flex: 1; line-height: 1.3; }
  .detail-close { background: none; border: none; color: var(--text-dim); cursor: pointer; font-size: 20px; padding: 4px 8px; border-radius: 4px; }
  .detail-close:hover { background: var(--surface2); color: var(--text); }
  .detail-actions { padding: 12px 20px; border-bottom: 1px solid var(--border); display: flex; gap: 8px; flex-shrink: 0; flex-wrap: wrap; }
  .detail-body { flex: 1; overflow-y: auto; padding: 16px 20px; }
  .detail-body::-webkit-scrollbar { width: 4px; }
  .detail-body::-webkit-scrollbar-thumb { background: var(--border); border-radius: 2px; }
  .detail-body h3 { font-size: 13px; font-weight: 700; text-transform: uppercase; letter-spacing: 0.5px; color: var(--text-dim); margin: 20px 0 8px; }
  .detail-body h3:first-child { margin-top: 0; }
  .detail-body .md-content { font-size: 13px; line-height: 1.6; color: var(--text); }
  .detail-body .md-content p { margin-bottom: 8px; }
  .detail-body .md-content code { background: var(--surface2); padding: 2px 6px; border-radius: 3px; font-size: 12px; }
  .detail-body .md-content pre { background: var(--bg); padding: 12px; border-radius: 6px; overflow-x: auto; margin: 8px 0; }
  .detail-body .md-content pre code { background: none; padding: 0; }
  .comment { background: var(--surface2); border: 1px solid var(--border); border-radius: 8px; padding: 12px; margin-bottom: 8px; }
  .comment .comment-author { font-size: 13px; font-weight: 600; color: var(--accent); }
  .comment .comment-time { font-size: 11px; color: var(--text-dim); margin-left: 8px; }
  .comment .comment-body { font-size: 13px; line-height: 1.5; margin-top: 6px; }

  /* Runs sidebar */
  .runs-panel { width: 280px; flex-shrink: 0; background: var(--surface); border-left: 1px solid var(--border); display: flex; flex-direction: column; overflow: hidden; }
  .runs-header { padding: 12px 16px; font-size: 12px; font-weight: 700; text-transform: uppercase; letter-spacing: 0.5px; color: var(--text-dim); border-bottom: 1px solid var(--border); flex-shrink: 0; display: flex; align-items: center; justify-content: space-between; }
  .runs-list { flex: 1; overflow-y: auto; padding: 8px; }
  .run-item { padding: 8px 10px; border-radius: 6px; background: var(--surface2); border: 1px solid var(--border); margin-bottom: 6px; font-size: 12px; }
  .run-item .run-id { font-weight: 600; color: var(--text-dim); }
  .run-item .run-title { margin-top: 2px; line-height: 1.3; }
  .run-item .run-time { font-size: 11px; color: var(--text-dim); margin-top: 4px; }
  .status-badge { display: inline-block; padding: 1px 6px; border-radius: 3px; font-size: 11px; font-weight: 600; }
  .status-badge.success { background: rgba(34,197,94,0.15); color: var(--green); }
  .status-badge.failure { background: rgba(239,68,68,0.15); color: var(--red); }
  .status-badge.running { background: rgba(234,179,8,0.15); color: var(--yellow); }
  .status-badge.queued { background: rgba(59,130,246,0.15); color: var(--blue); }
  .status-badge.unknown { background: rgba(107,114,128,0.15); color: var(--gray); }

  /* State machine */
  .state-machine { padding: 12px 16px; border-bottom: 1px solid var(--border); flex-shrink: 0; }
  .state-flow { display: flex; align-items: center; gap: 0; flex-wrap: wrap; }
  .state-node { padding: 4px 10px; border-radius: 4px; font-size: 11px; font-weight: 600; border: 1px solid var(--border); text-transform: uppercase; letter-spacing: 0.3px; }
  .state-node.active { border-width: 2px; box-shadow: 0 0 8px currentColor; }
  .state-arrow { color: var(--text-dim); font-size: 14px; padding: 0 4px; }

  /* Modal */
  .modal-overlay { position: fixed; inset: 0; background: rgba(0,0,0,0.6); z-index: 200; display: none; align-items: center; justify-content: center; backdrop-filter: blur(4px); }
  .modal-overlay.open { display: flex; }
  .modal { background: var(--surface); border: 1px solid var(--border); border-radius: 12px; width: 520px; max-width: 90vw; max-height: 80vh; display: flex; flex-direction: column; box-shadow: 0 20px 60px rgba(0,0,0,0.5); }
  .modal-header { padding: 16px 20px; border-bottom: 1px solid var(--border); display: flex; align-items: center; justify-content: space-between; }
  .modal-header h2 { font-size: 16px; }
  .modal-body { padding: 16px 20px; overflow-y: auto; flex: 1; }
  .modal-body label { display: block; font-size: 12px; font-weight: 600; color: var(--text-dim); text-transform: uppercase; letter-spacing: 0.3px; margin-bottom: 6px; margin-top: 12px; }
  .modal-body label:first-child { margin-top: 0; }
  .modal-body input, .modal-body textarea { width: 100%; background: var(--bg); border: 1px solid var(--border); border-radius: 6px; padding: 8px 12px; color: var(--text); font-size: 14px; font-family: inherit; }
  .modal-body textarea { min-height: 120px; resize: vertical; line-height: 1.5; }
  .modal-body input:focus, .modal-body textarea:focus { outline: none; border-color: var(--accent); box-shadow: 0 0 0 2px rgba(88,166,255,0.2); }
  .modal-footer { padding: 12px 20px; border-top: 1px solid var(--border); display: flex; justify-content: flex-end; gap: 8px; }

  /* Toast */
  .toast-container { position: fixed; bottom: 20px; right: 20px; z-index: 300; display: flex; flex-direction: column; gap: 8px; }
  .toast { padding: 10px 16px; border-radius: 8px; font-size: 13px; background: var(--surface2); border: 1px solid var(--border); animation: slideIn 0.3s ease; box-shadow: 0 4px 12px rgba(0,0,0,0.3); }
  .toast.success { border-left: 3px solid var(--green); }
  .toast.error { border-left: 3px solid var(--red); }
  @keyframes slideIn { from { transform: translateX(100%); opacity: 0; } to { transform: translateX(0); opacity: 1; } }

  /* Empty state */
  .empty { text-align: center; color: var(--text-dim); padding: 32px; font-size: 13px; }
  .empty .empty-icon { font-size: 32px; margin-bottom: 8px; opacity: 0.5; }

  /* Responsive */
  @media (max-width: 1200px) {
    .runs-panel { display: none; }
  }
  @media (max-width: 900px) {
    .detail-panel.open { width: 360px; }
  }

  /* Loading */
  .loading { opacity: 0.5; pointer-events: none; }
  .spinner { display: inline-block; width: 14px; height: 14px; border: 2px solid var(--border); border-top-color: var(--accent); border-radius: 50%; animation: spin 0.6s linear infinite; }
  @keyframes spin { to { transform: rotate(360deg); } }

  /* Runner info bar */
  .runner-bar { padding: 8px 16px; border-bottom: 1px solid var(--border); flex-shrink: 0; display: flex; align-items: center; gap: 8px; font-size: 12px; }
</style>
</head>
<body>

<!-- Header -->
<div class="header">
  <h1><span>Claude CI</span> Dashboard</h1>
  <span class="repo-badge" id="repo-badge">aaron/claude-ci-demo</span>
  <div class="stats-bar" id="stats-bar">
    <div class="stat open"><span class="num" id="stat-open">-</span> open</div>
    <div class="stat closed"><span class="num" id="stat-closed">-</span> closed</div>
    <div class="stat runs"><span class="num" id="stat-runs">-</span> runs</div>
    <div class="stat failed"><span class="num" id="stat-failed">-</span> failed</div>
    <div class="stat" id="runner-stat">-</div>
    <button class="btn btn-sm" onclick="refresh()" title="Refresh">
      <span id="refresh-icon">&#x21bb;</span>
    </button>
    <button class="btn btn-primary btn-sm" onclick="openCreateModal()">+ New Issue</button>
  </div>
</div>

<!-- Main -->
<div class="main">
  <div class="kanban" id="kanban"></div>
  <div class="detail-panel" id="detail-panel">
    <div class="detail-header">
      <h2 id="detail-title"></h2>
      <button class="detail-close" onclick="closeDetail()">&times;</button>
    </div>
    <div class="detail-actions" id="detail-actions"></div>
    <div class="detail-body" id="detail-body"></div>
  </div>
  <div class="runs-panel">
    <div class="runs-header">
      <span>Workflow Runs</span>
      <span id="runs-count" style="font-weight:400"></span>
    </div>
    <div class="runner-bar" id="runner-bar"></div>
    <div class="state-machine" id="state-machine"></div>
    <div class="runs-list" id="runs-list"></div>
  </div>
</div>

<!-- Create Issue Modal -->
<div class="modal-overlay" id="create-modal">
  <div class="modal">
    <div class="modal-header">
      <h2>Create Issue</h2>
      <button class="detail-close" onclick="closeCreateModal()">&times;</button>
    </div>
    <div class="modal-body">
      <label>Title</label>
      <input type="text" id="create-title" placeholder="What needs to be done?">
      <label>Body (markdown)</label>
      <textarea id="create-body" placeholder="Describe the issue..."></textarea>
    </div>
    <div class="modal-footer">
      <button class="btn" onclick="closeCreateModal()">Cancel</button>
      <button class="btn btn-primary" onclick="createIssue()">Create</button>
    </div>
  </div>
</div>

<!-- Reply Modal -->
<div class="modal-overlay" id="reply-modal">
  <div class="modal">
    <div class="modal-header">
      <h2 id="reply-title">Reply</h2>
      <button class="detail-close" onclick="closeReplyModal()">&times;</button>
    </div>
    <div class="modal-body">
      <label>Comment</label>
      <textarea id="reply-body" placeholder="Write your comment..."></textarea>
    </div>
    <div class="modal-footer">
      <button class="btn" onclick="closeReplyModal()">Cancel</button>
      <button class="btn btn-primary" onclick="submitReply()">Comment</button>
    </div>
  </div>
</div>

<!-- Toasts -->
<div class="toast-container" id="toast-container"></div>

<script>
const API = '';
let allIssues = [];
let selectedIssue = null;
let autoRefreshInterval = null;

// --- API calls ---
async function api(path, opts = {}) {
  const res = await fetch(API + path, opts);
  if (!res.ok) {
    const err = await res.json().catch(() => ({ error: res.statusText }));
    throw new Error(err.error || res.statusText);
  }
  return res.json();
}

// --- Data loading ---
async function loadAll() {
  document.getElementById('kanban').classList.add('loading');
  try {
    const [issues, runs, stats] = await Promise.all([
      api('/api/issues?state=all'),
      api('/api/runs?limit=10'),
      api('/api/stats'),
    ]);
    allIssues = issues;
    renderStats(stats);
    renderKanban(issues);
    renderRuns(runs);
    renderStateMachine(stats, issues);
    renderRunnerBar(stats);
  } catch (e) {
    toast('Failed to load: ' + e.message, 'error');
  }
  document.getElementById('kanban').classList.remove('loading');
}

function refresh() {
  const icon = document.getElementById('refresh-icon');
  icon.innerHTML = '<span class="spinner"></span>';
  loadAll().finally(() => {
    setTimeout(() => icon.innerHTML = '&#x21bb;', 300);
  });
}

// --- Rendering ---
function renderStats(stats) {
  document.getElementById('stat-open').textContent = stats.open_issues;
  document.getElementById('stat-closed').textContent = stats.closed_issues;
  document.getElementById('stat-runs').textContent = stats.total_runs;
  document.getElementById('stat-failed').textContent = stats.failed_runs;
  document.getElementById('repo-badge').textContent = stats.repo;
}

function renderRunnerBar(stats) {
  const bar = document.getElementById('runner-bar');
  if (!stats.runners || stats.runners.length === 0) {
    bar.innerHTML = '<span class="runner-dot offline"></span> No runners';
    return;
  }
  const r = stats.runners[0];
  const status = r.status || 'unknown';
  const dotClass = status === 'idle' ? 'online' : status === 'active' ? 'busy' : 'offline';
  bar.innerHTML = `<span class="runner-dot ${dotClass}"></span> ${r.name || '?'} &mdash; ${status}`;
}

function renderStateMachine(stats, issues) {
  const sm = document.getElementById('state-machine');
  const stateCounts = stats.state_counts || {};
  const states = ['new', 'analyzing', 'decided', 'resolved'];
  const colors = { new: '#06b6d4', analyzing: '#eab308', decided: '#3b82f6', resolved: '#22c55e' };

  let html = '<div class="state-flow">';
  states.forEach((s, i) => {
    const count = stateCounts[s] || 0;
    const color = colors[s];
    html += `<span class="state-node" style="color:${color}; border-color:${color}; ${count ? 'box-shadow: 0 0 8px ' + color : 'opacity: 0.5'}">${s} (${count})</span>`;
    if (i < states.length - 1) {
      html += '<span class="state-arrow">&rarr;</span>';
    }
  });
  html += '</div>';
  sm.innerHTML = html;
}

function renderKanban(issues) {
  const kanban = document.getElementById('kanban');
  const states = ['new', 'analyzing', 'decided', 'resolved'];
  const colors = { new: '#06b6d4', analyzing: '#eab308', decided: '#3b82f6', resolved: '#22c55e' };

  let html = '';
  states.forEach(state => {
    const stateIssues = issues.filter(i => i.state === 'open' && i.ci_state === state);
    const color = colors[state];

    html += `<div class="column col-${state}">`;
    html += `<div class="column-header"><span style="color:${color}">${state.toUpperCase()}</span><span class="count">${stateIssues.length}</span></div>`;
    html += `<div class="column-body">`;

    if (stateIssues.length === 0) {
      html += '<div class="empty"><div class="empty-icon">&#x2205;</div>No issues</div>';
    } else {
      stateIssues.forEach(issue => {
        const active = selectedIssue && selectedIssue.number === issue.number ? ' active' : '';
        html += `<div class="card${active}" onclick="openDetail(${issue.number})" data-issue="${issue.number}">`;
        html += `<div class="card-num">#${issue.number} &middot; ${issue.age}</div>`;
        html += `<div class="card-title">${esc(issue.title)}</div>`;
        if (issue.ci_state_label) {
          html += `<div class="card-meta"><span class="card-label">${esc(issue.ci_state_label)}</span></div>`;
        }
        html += '</div>';
      });
    }

    html += '</div></div>';
  });

  kanban.innerHTML = html;
}

function renderRuns(runs) {
  const list = document.getElementById('runs-list');
  document.getElementById('runs-count').textContent = `(${runs.length})`;

  if (!runs.length) {
    list.innerHTML = '<div class="empty">No recent runs</div>';
    return;
  }

  let html = '';
  runs.forEach(run => {
    const status = run.status || 'unknown';
    html += `<div class="run-item">`;
    html += `<span class="run-id">#${run.id}</span> <span class="status-badge ${status}">${status}</span>`;
    html += `<div class="run-title">${esc(run.short_title)}</div>`;
    html += `<div class="run-time">${run.age}</div>`;
    html += '</div>';
  });
  list.innerHTML = html;
}

// --- Detail panel ---
async function openDetail(number) {
  const panel = document.getElementById('detail-panel');
  const body = document.getElementById('detail-body');
  const actions = document.getElementById('detail-actions');
  panel.classList.add('open');
  body.innerHTML = '<div class="empty"><span class="spinner"></span> Loading...</div>';
  actions.innerHTML = '';

  try {
    const data = await api(`/api/issues/${number}`);
    const issue = data.issue;
    const comments = data.comments || [];
    selectedIssue = issue;

    document.getElementById('detail-title').textContent = `#${issue.number} ${issue.title}`;

    // Actions
    const nextStates = issue.ci_next_states || [];
    let actHtml = '';
    actHtml += `<button class="btn btn-sm" onclick="openReplyModal(${issue.number})">Reply</button>`;
    actHtml += `<button class="btn btn-sm btn-primary" onclick="quickReply(${issue.number}, 'unblocked')">Unblocked</button>`;
    actHtml += `<button class="btn btn-sm" onclick="quickReply(${issue.number}, 'close as resolved')">Close Resolved</button>`;
    nextStates.forEach(s => {
      const label = LABEL_MAP[s] || s;
      actHtml += `<button class="btn btn-sm" onclick="setLabel(${issue.number}, '${label}')">${s}</button>`;
    });
    actions.innerHTML = actHtml;

    // Body
    let bHtml = '';
    bHtml += '<h3>Description</h3>';
    bHtml += `<div class="md-content">${renderMd(issue.body || '(no description)')}</div>`;

    if (comments.length) {
      bHtml += `<h3>Comments (${comments.length})</h3>`;
      comments.forEach(c => {
        const author = c.user?.login || '?';
        const time = timeAgo(c.created_at);
        bHtml += `<div class="comment">`;
        bHtml += `<span class="comment-author">${esc(author)}</span><span class="comment-time">${time}</span>`;
        bHtml += `<div class="comment-body">${renderMd(c.body)}</div>`;
        bHtml += '</div>';
      });
    }

    body.innerHTML = bHtml;
    renderKanban(allIssues);
  } catch (e) {
    body.innerHTML = `<div class="toast error">Error: ${esc(e.message)}</div>`;
  }
}

function closeDetail() {
  document.getElementById('detail-panel').classList.remove('open');
  selectedIssue = null;
  renderKanban(allIssues);
}

// --- Actions ---
async function approveIssue(number) {
  try {
    await api(`/api/issues/${number}/approve`, { method: 'POST' });
    toast(`Resolved #${number}`);
    refresh();
    if (selectedIssue && selectedIssue.number === number) openDetail(number);
  } catch (e) {
    toast('Error: ' + e.message, 'error');
  }
}

async function setLabel(number, label) {
  try {
    await api(`/api/issues/${number}/label`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ label }),
    });
    toast(`Moved #${number} to ${label}`);
    refresh();
    if (selectedIssue && selectedIssue.number === number) openDetail(number);
  } catch (e) {
    toast('Error: ' + e.message, 'error');
  }
}

function openCreateModal() {
  document.getElementById('create-modal').classList.add('open');
  document.getElementById('create-title').value = '';
  document.getElementById('create-body').value = '';
  setTimeout(() => document.getElementById('create-title').focus(), 100);
}

function closeCreateModal() {
  document.getElementById('create-modal').classList.remove('open');
}

async function createIssue() {
  const title = document.getElementById('create-title').value.trim();
  const body = document.getElementById('create-body').value.trim();
  if (!title) return;
  try {
    await api('/api/issues', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ title, body }),
    });
    toast(`Created: ${title}`);
    closeCreateModal();
    refresh();
  } catch (e) {
    toast('Error: ' + e.message, 'error');
  }
}

let replyNumber = null;
function openReplyModal(number) {
  replyNumber = number;
  document.getElementById('reply-modal').classList.add('open');
  document.getElementById('reply-title').textContent = `Reply to #${number}`;
  document.getElementById('reply-body').value = '';
  setTimeout(() => document.getElementById('reply-body').focus(), 100);
}

function closeReplyModal() {
  document.getElementById('reply-modal').classList.remove('open');
  replyNumber = null;
}

async function submitReply() {
  const body = document.getElementById('reply-body').value.trim();
  if (!body || !replyNumber) return;
  try {
    await api(`/api/issues/${replyNumber}/comment`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ body }),
    });
    toast(`Commented on #${replyNumber}`);
    closeReplyModal();
    if (selectedIssue && selectedIssue.number === replyNumber) openDetail(replyNumber);
  } catch (e) {
    toast('Error: ' + e.message, 'error');
  }
}

// --- Quick replies ---
async function quickReply(number, text) {
  try {
    await api(`/api/issues/${number}/comment`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ body: text }),
    });
    toast(`Quick reply on #${number}: ${text}`);
    if (text === 'close as resolved') {
      await api(`/api/issues/${number}/label`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ label: 'resolved' }),
      });
    }
    refresh();
    if (selectedIssue && selectedIssue.number === number) openDetail(number);
  } catch (e) {
    toast('Error: ' + e.message, 'error');
  }
}

// --- Utilities ---
const LABEL_MAP = {
  analyzing: 'analyzing',
  decided: 'decided',
  resolved: 'resolved',
};

function esc(s) {
  const d = document.createElement('div');
  d.textContent = s || '';
  return d.innerHTML;
}

function timeAgo(ts) {
  if (!ts) return '';
  const d = new Date(ts);
  const now = Date.now();
  const diff = (now - d.getTime()) / 1000;
  if (diff < 60) return 'just now';
  if (diff < 3600) return Math.floor(diff / 60) + 'm ago';
  if (diff < 86400) return Math.floor(diff / 3600) + 'h ago';
  return Math.floor(diff / 86400) + 'd ago';
}

function renderMd(text) {
  if (!text) return '';
  return esc(text)
    .replace(/\n\n/g, '</p><p>')
    .replace(/\n/g, '<br>')
    .replace(/`([^`]+)`/g, '<code>$1</code>')
    .replace(/\*\*([^*]+)\*\*/g, '<strong>$1</strong>')
    .replace(/\*([^*]+)\*/g, '<em>$1</em>')
    .replace(/^### (.+)$/gm, '<strong>$1</strong>')
    .replace(/^## (.+)$/gm, '<strong style="font-size:15px">$1</strong>')
    .replace(/^# (.+)$/gm, '<strong style="font-size:16px">$1</strong>');
}

function toast(msg, type = 'success') {
  const container = document.getElementById('toast-container');
  const el = document.createElement('div');
  el.className = 'toast ' + type;
  el.textContent = msg;
  container.appendChild(el);
  setTimeout(() => el.remove(), 3000);
}

// --- Keyboard shortcuts ---
document.addEventListener('keydown', e => {
  if (e.key === 'Escape') {
    closeDetail();
    closeCreateModal();
    closeReplyModal();
  }
  if (e.key === 'r' && !e.target.matches('input,textarea') && !e.ctrlKey) {
    refresh();
  }
  if (e.key === 'n' && !e.target.matches('input,textarea') && !e.ctrlKey) {
    openCreateModal();
  }
});

// Enter in create modal submits
document.getElementById('create-title').addEventListener('keydown', e => {
  if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); createIssue(); }
});

// --- Init ---
loadAll();
autoRefreshInterval = setInterval(loadAll, 30000);
</script>
</body>
</html>"""


@app.route("/")
def index():
    return render_template_string(DASHBOARD_HTML)


def main():
    parser = argparse.ArgumentParser(description="Claude CI Dashboard — Chook Unblocker — Web GUI")
    parser.add_argument("--port", type=int, default=8100, help="Port (default: 8100)")
    parser.add_argument("--debug", action="store_true", help="Debug mode")
    parser.add_argument("--host", default="0.0.0.0", help="Bind address (default: 0.0.0.0)")
    args = parser.parse_args()
    print(f"Claude CI Dashboard — Chook Unblocker -> http://localhost:{args.port}")
    app.run(host=args.host, port=args.port, debug=args.debug)


if __name__ == "__main__":
    main()
