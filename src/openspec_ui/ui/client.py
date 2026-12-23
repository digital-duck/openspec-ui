"""HTTP client for the engine API. The only way the console touches the engine."""

from __future__ import annotations

from typing import Any, Optional

import httpx


class ApiError(Exception):
    """A request failed. `message` is safe to show to the user as-is."""

    def __init__(self, message: str, status: Optional[int] = None) -> None:
        super().__init__(message)
        self.message = message
        self.status = status


class ApiClient:
    def __init__(self, base_url: str = "http://127.0.0.1:8000", http: Optional[httpx.Client] = None) -> None:
        self.base_url = base_url.rstrip("/")
        # `http` may be any httpx-compatible client (tests pass FastAPI's TestClient).
        self._http = http or httpx.Client(base_url=self.base_url, timeout=15.0)

    def _call(self, method: str, path: str, **kw: Any) -> Any:
        try:
            resp = self._http.request(method, path, **kw)
        except httpx.TransportError:
            raise ApiError(f"Engine unreachable at {self.base_url}. Is `openspec-ui serve` running?") from None
        if resp.status_code >= 400:
            try:
                detail = resp.json().get("detail", resp.text)
            except ValueError:
                detail = resp.text
            if isinstance(detail, list):  # FastAPI validation errors
                detail = "; ".join(str(d.get("msg", d)) for d in detail)
            raise ApiError(str(detail), resp.status_code)
        return resp.json()

    # runs
    def runs(self) -> list[dict]:
        return self._call("GET", "/runs")

    def run(self, run_id: str) -> dict:
        return self._call("GET", f"/runs/{run_id}")

    def create_run(self, change_name: str, intent: Optional[str]) -> dict:
        return self._call("POST", "/runs", json={"change_name": change_name, "intent": intent})

    def advance(self, run_id: str) -> dict:
        return self._call("POST", f"/runs/{run_id}/advance")

    def cancel(self, run_id: str) -> dict:
        return self._call("POST", f"/runs/{run_id}/cancel")

    # decisions
    def decide(self, run_id: str, gate: str, type: str, comment: Optional[str], user_id: Optional[str] = None) -> dict:
        return self._call("POST", f"/runs/{run_id}/decisions",
                          json={"gate": gate, "type": type, "comment": comment, "user_id": user_id})

    def answer(self, run_id: str, answer: str, user_id: Optional[str] = None) -> dict:
        return self._call("POST", f"/runs/{run_id}/answer", json={"answer": answer, "user_id": user_id})

    def decisions(self, run_id: str) -> list[dict]:
        return self._call("GET", f"/runs/{run_id}/decisions")

    # review data
    def trace(self, run_id: str) -> dict:
        return self._call("GET", f"/runs/{run_id}/events")

    def artifacts(self, run_id: str) -> list[dict]:
        return self._call("GET", f"/runs/{run_id}/artifacts")

    def diff(self, run_id: str) -> dict:
        return self._call("GET", f"/runs/{run_id}/diff")

    def evidence(self, run_id: str) -> list[dict]:
        return self._call("GET", f"/runs/{run_id}/evidence")

    # roadmaps
    def roadmap_repos(self, fresh: bool = False) -> list[dict]:
        return self._call("GET", "/roadmap/repos", params={"fresh": True} if fresh else {})

    def roadmap(self, repo: str) -> dict:
        return self._call("GET", "/roadmap", params={"repo": repo})

    def roadmap_document(self, repo: str, kind: str, name: str) -> dict:
        return self._call("GET", "/roadmap/document", params={"repo": repo, "kind": kind, "name": name})

    def refresh_roadmap(self, repo: str) -> dict:
        return self._call("POST", "/roadmap/refresh", json={"repo": repo})

    def snapshot_roadmap(self, repo: str, name: str) -> dict:
        return self._call("POST", "/roadmap/snapshot", json={"repo": repo, "name": name})

    # the Console's chat
    def chat(self, repo: str, change: Optional[str] = None) -> dict:
        return self._call("GET", "/chat", params={"repo": repo} | ({"change": change} if change else {}))

    def chat_send(self, repo: str, message: str, change: Optional[str] = None) -> dict:
        return self._call("POST", "/chat/send", json={"repo": repo, "message": message, "change": change})

    def chat_accept_all(self, repo: str, on: bool) -> dict:
        return self._call("POST", "/chat/accept-all", json={"repo": repo, "on": on})

    def chat_action(self, repo: str, action: str, change: Optional[str] = None, name: Optional[str] = None) -> dict:
        return self._call("POST", "/chat/action", json={"repo": repo, "action": action, "change": change, "name": name})

    def chat_answer(self, repo: str, ask_id: str, decision: Optional[str] = None,
                    answers: Optional[dict] = None) -> dict:
        return self._call("POST", "/chat/answer", json={"repo": repo, "id": ask_id, "decision": decision, "answers": answers})

    def chat_stop(self, repo: str) -> dict:
        return self._call("POST", "/chat/stop", json={"repo": repo})

    def chat_new(self, repo: str) -> dict:
        return self._call("POST", "/chat/new", json={"repo": repo})

    # the Chat Log
    def log_sessions(self, repo: Optional[str] = None, change: Optional[str] = None,
                     since: Optional[str] = None, q: Optional[str] = None) -> dict:
        wanted = {"repo": repo, "change": change, "since": since, "q": q}
        return self._call("GET", "/log/sessions", params={k: v for k, v in wanted.items() if v})

    def log_session(self, session_id: str) -> dict:
        return self._call("GET", f"/log/sessions/{session_id}")
