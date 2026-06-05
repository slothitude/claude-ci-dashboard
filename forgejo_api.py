"""Forgejo API client — urllib only, no external deps."""

import json
import urllib.request
import urllib.error
import os
import time


class ForgejoClient:
    def __init__(self, base_url=None, token=None, repo=None):
        self.base_url = (base_url or os.environ.get(
            "FORGEJO_URL", "http://192.168.0.33:3200")).rstrip("/")
        self.token = token or os.environ.get("FORGEJO_TOKEN", "")
        self.repo = repo or os.environ.get("FORGEJO_REPO", "aaron/claude-ci-demo")
        self._owner, self._repo = self.repo.split("/", 1)

    def _url(self, path):
        return f"{self.base_url}/api/v1/repos/{self._owner}/{self._repo}{path}"

    def _request(self, method, path, data=None):
        url = self._url(path)
        headers = {
            "Authorization": f"token {self.token}",
            "Content-Type": "application/json",
        }
        body = json.dumps(data).encode() if data else None
        req = urllib.request.Request(url, data=body, headers=headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=15) as resp:
                raw = resp.read().decode()
                return json.loads(raw) if raw else {}
        except urllib.error.HTTPError as e:
            raw = e.read().decode()
            raise RuntimeError(f"Forgejo {e.code}: {raw}") from None

    # --- Issues ---

    def list_issues(self, state="all", labels=None):
        params = [f"state={state}"]
        if labels:
            params.append(f"labels={','.join(labels)}")
        path = f"/issues?{'&'.join(params)}"
        return self._request("GET", path)

    def get_issue(self, number):
        return self._request("GET", f"/issues/{number}")

    def create_issue(self, title, body):
        return self._request("POST", "/issues", {"title": title, "body": body})

    def comment_on_issue(self, number, body):
        return self._request("POST", f"/issues/{number}/comments", {"body": body})

    def list_comments(self, issue_number):
        return self._request("GET", f"/issues/{issue_number}/comments")

    # --- Labels ---

    def list_labels(self):
        return self._request("GET", "/labels")

    def set_label(self, issue_number, label):
        """Replace all labels on an issue with a single label."""
        self._request("PUT", f"/issues/{issue_number}/labels", {"labels": [label]})

    def remove_label(self, issue_number, label_id):
        self._request("DELETE", f"/issues/{issue_number}/labels/{label_id}")

    # --- Pull Requests ---

    def list_pulls(self, state="all"):
        return self._request("GET", f"/pulls?state={state}")

    def get_pull(self, number):
        return self._request("GET", f"/pulls/{number}")

    # --- Actions ---

    def list_runs(self, limit=10):
        return self._request("GET", f"/actions/runs?limit={limit}") or []

    def list_runners(self):
        data = self._request("GET", "/actions/runners")
        return data if isinstance(data, list) else data.get("runners", [])

    # --- Repo ---

    def get_repo_info(self):
        return self._request("GET", "")
