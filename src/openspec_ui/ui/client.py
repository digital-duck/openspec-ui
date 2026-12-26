"""HTTP client for the engine API. The only way the console touches the engine."""

from __future__ import annotations

from typing import Any, Optional

import httpx

from openspec_ui.ui.errors import ApiError  # noqa: F401 - the pages import it from here


class ApiClient:
    def __init__(self, base_url: str = "http://127.0.0.1:8001", http: Optional[httpx.Client] = None) -> None:
        self.base_url = base_url.rstrip("/")
        # `http` may be any httpx-compatible client (tests pass FastAPI's TestClient).
        self._http = http or httpx.Client(base_url=self.base_url, timeout=15.0)

    def _call(self, method: str, path: str, **kw: Any) -> Any:
        try:
            resp = self._http.request(method, path, **kw)
        except httpx.TransportError:
            raise ApiError(f"Engine unreachable at {self.base_url}. Is `openspec-console serve` running?") from None
        if resp.status_code >= 400:
            try:
                detail = resp.json().get("detail", resp.text)
            except ValueError:
                detail = resp.text
            if isinstance(detail, list):  # FastAPI validation errors
                detail = "; ".join(str(d.get("msg", d)) for d in detail)
            raise ApiError(str(detail), resp.status_code)
        return resp.json()

    # roadmaps
    def roadmap_repos(self, fresh: bool = False) -> list[dict]:
        return self._call("GET", "/roadmap/repos", params={"fresh": True} if fresh else {})

    def roadmap_tool(self) -> dict:
        return self._call("GET", "/roadmap/tool")

    def roadmap(self, repo: str) -> dict:
        return self._call("GET", "/roadmap", params={"repo": repo})

    def roadmap_document(self, repo: str, kind: str, name: str) -> dict:
        return self._call("GET", "/roadmap/document", params={"repo": repo, "kind": kind, "name": name})

    def refresh_roadmap(self, repo: str) -> dict:
        return self._call("POST", "/roadmap/refresh", json={"repo": repo})

    def snapshot_roadmap(self, repo: str, name: str) -> dict:
        return self._call("POST", "/roadmap/snapshot", json={"repo": repo, "name": name})

    # the Settings page
    def settings(self) -> dict:
        return self._call("GET", "/settings")

    def save_settings(self, **changes: Any) -> dict:
        """Set the given settings; None puts one back to its default."""
        return self._call("PUT", "/settings", json=changes)

    # the Console's chat
    def chat(self, repo: str, change: Optional[str] = None, after: int = -1) -> dict:
        """The chat view; `events` are those after the given number."""
        return self._call("GET", "/chat", params={"repo": repo, "after": after} | ({"change": change} if change else {}))

    def chat_send(self, repo: str, message: str, change: Optional[str] = None) -> dict:
        return self._call("POST", "/chat/send", json={"repo": repo, "message": message, "change": change})

    def chat_sync_now(self, repo: str, on: bool, change: Optional[str] = None) -> dict:
        return self._call("POST", "/chat/sync-now", json={"repo": repo, "on": on, "change": change})

    def chat_accept_all(self, repo: str, on: bool, change: Optional[str] = None) -> dict:
        return self._call("POST", "/chat/accept-all", json={"repo": repo, "on": on, "change": change})

    def chat_action(self, repo: str, action: str, change: Optional[str] = None, name: Optional[str] = None) -> dict:
        return self._call("POST", "/chat/action", json={"repo": repo, "action": action, "change": change, "name": name})

    def chat_batch(self, repo: str, changes: list[str], change: Optional[str] = None, action: str = "apply") -> dict:
        return self._call("POST", "/chat/batch", json={"repo": repo, "changes": changes, "change": change, "action": action})

    def chat_answer(self, repo: str, ask_id: str, decision: Optional[str] = None,
                    answers: Optional[dict] = None) -> dict:
        return self._call("POST", "/chat/answer", json={"repo": repo, "id": ask_id, "decision": decision, "answers": answers})

    def chat_stop(self, repo: str, change: Optional[str] = None) -> dict:
        return self._call("POST", "/chat/stop", json={"repo": repo, "change": change})

    def chat_new(self, repo: str, change: Optional[str] = None) -> dict:
        return self._call("POST", "/chat/new", json={"repo": repo, "change": change})

    # the worktree of an archived change
    def worktree_check(self, repo: str, change: str) -> dict:
        return self._call("GET", "/worktree/check", params={"repo": repo, "change": change}, timeout=60.0)  # asks GitHub

    def worktree_remove(self, repo: str, change: str, seen: list[str]) -> dict:
        return self._call("POST", "/worktree/remove", json={"repo": repo, "change": change, "seen": seen}, timeout=60.0)

    def request_change(self, repo: str, change: str, document: str, comment: str) -> dict:
        return self._call("POST", "/chat/request-change",
                          json={"repo": repo, "change": change, "document": document, "comment": comment})

    # decisions
    def decisions(self, repo: str) -> dict:
        return self._call("GET", "/decisions", params={"repo": repo})

    def decide(self, repo: str, decision_id: str, answers: dict) -> dict:
        return self._call("POST", "/decisions/answer", json={"repo": repo, "id": decision_id, "answers": answers})

    def approve(self, repo: str, change: str, document: str, fingerprint: str) -> dict:
        return self._call("POST", "/decisions/approve",
                          json={"repo": repo, "change": change, "document": document, "fingerprint": fingerprint})

    # the Chat Log
    def log_sessions(self, repo: Optional[str] = None, change: Optional[str] = None,
                     since: Optional[str] = None, q: Optional[str] = None,
                     store: Optional[str] = None) -> dict:
        wanted = {"repo": repo, "change": change, "since": since, "q": q, "store": store}
        return self._call("GET", "/log/sessions", params={k: v for k, v in wanted.items() if v})

    def log_session(self, session_id: str) -> dict:
        return self._call("GET", f"/log/sessions/{session_id}")
