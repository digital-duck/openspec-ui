"""The Chat Log: finding and rereading recorded conversations. Read-only; everything comes from the database.

It never calls the store command, so conversations of repos that are no longer registered still show.
Turns are grouped from the events (a `user` event starts one, `finished` ends it), so a turn that never finished still shows.
Search runs here over decoded values: a SQL LIKE on the JSON column would miss text stored escaped.
"""

from __future__ import annotations

import json
import uuid
from collections import defaultdict
from datetime import datetime, timezone
from typing import Any, Iterable, Optional

from .db.models import ChatEvent, ChatSession

MATCHES = 3  # matching lines shown per conversation
LINE = 200  # longest matching line shown


class LogError(Exception):
    """A request the log cannot answer. `status` is the HTTP status it maps to."""

    def __init__(self, message: str, status: int = 422) -> None:
        super().__init__(message)
        self.status = status


def _aware(moment: datetime) -> datetime:
    return moment if moment.tzinfo else moment.replace(tzinfo=timezone.utc)


def _strings(value: Any) -> list[str]:
    if isinstance(value, str):
        return [value]
    if isinstance(value, dict):
        return [s for v in value.values() for s in _strings(v)]
    if isinstance(value, (list, tuple)):
        return [s for v in value for s in _strings(v)]
    return []


def _questions(data: dict[str, Any]) -> list[str]:
    asked = [q.get("question", "") for q in data.get("questions") or [] if isinstance(q, dict)]
    return [*asked, *(([data["question"]] if isinstance(data.get("question"), str) else []))]


def searchable(event: ChatEvent) -> list[str]:
    """The text of an event that a search looks in: what was said, asked, failed, run or edited."""
    kind, data = event.kind, event.payload or {}
    if kind in ("user", "message"):
        return [str(data.get("text", ""))]
    if kind == "question":
        return _questions(data)
    if kind == "error":
        return [str(data.get("reason", ""))]
    if kind == "tool_call":
        return [str(data.get("tool", "")), *_strings(data.get("input"))]
    if kind == "file_edit":
        return [str(data.get("path") or "")]
    return []


def _matching_lines(events: Iterable[ChatEvent], needle: str) -> list[dict[str, str]]:
    found = []
    for e in events:
        for text in searchable(e):
            for line in text.splitlines() or [text]:
                if needle in line.casefold():
                    found.append({"kind": e.kind, "line": " ".join(line.split())[:LINE]})
                    if len(found) == MATCHES:
                        return found
    return found


def _since(value: Optional[str]) -> Optional[datetime]:
    if not value:
        return None
    try:
        return datetime.strptime(value, "%Y-%m-%d").replace(tzinfo=timezone.utc)
    except ValueError:
        raise LogError(f"since must be a date like 2026-01-31, not {value!r}") from None


class ChatLog:
    def __init__(self, repo: Any, workspace_id: str) -> None:
        self._repo = repo
        self._workspace = workspace_id

    def _by_session(self) -> dict[uuid.UUID, list[ChatEvent]]:
        grouped: dict[uuid.UUID, list[ChatEvent]] = defaultdict(list)
        for e in self._repo.workspace_chat_events(self._workspace):
            grouped[e.session_id].append(e)
        return grouped

    @staticmethod
    def _summary(session: ChatSession, events: list[ChatEvent]) -> dict[str, Any]:
        changes: list[str] = []
        for e in events:
            change = e.payload.get("change") if e.kind == "user" else None
            if change and change not in changes:
                changes.append(change)
        last = max([_aware(session.updated_at), *(_aware(e.created_at) for e in events)])
        return {"id": str(session.id), "repo": session.repo, "changes": changes, "open": not session.closed,
                "started": _aware(session.created_at).isoformat(), "last_active": last.isoformat(),
                "turns": sum(e.kind == "user" for e in events), "matches": []}

    def sessions(self, repo: Optional[str] = None, change: Optional[str] = None,
                 since: Optional[str] = None, q: Optional[str] = None,
                 only: Optional[set[str]] = None) -> dict[str, Any]:
        """`only`: keep the repos in that set (those a store holds); `total` still counts every conversation."""
        floor = _since(since)
        needle = (q or "").strip().casefold()
        grouped = self._by_session()
        all_of_them = [self._summary(s, grouped.get(s.id, [])) for s in self._repo.chat_sessions(self._workspace)]
        everything = [s for s in all_of_them if only is None or s["repo"] in only]
        listed = []
        for summary in everything:
            if repo and summary["repo"] != repo or change and change not in summary["changes"]:
                continue
            if floor and datetime.fromisoformat(summary["last_active"]) < floor:
                continue
            if needle:
                summary["matches"] = _matching_lines(grouped.get(uuid.UUID(summary["id"]), []), needle)
                if not summary["matches"]:
                    continue
            listed.append(summary)
        listed.sort(key=lambda s: s["last_active"], reverse=True)
        return {"sessions": listed, "total": len(all_of_them),
                "repos": sorted({s["repo"] for s in everything}),
                "changes": sorted({c for s in everything if not repo or s["repo"] == repo for c in s["changes"]})}  # of that repo

    def session(self, session_id: str) -> dict[str, Any]:
        try:
            wanted = uuid.UUID(session_id)
        except ValueError:
            raise LogError(f"unknown conversation {session_id}", 404) from None
        found = self._repo.chat_session(self._workspace, wanted)
        if found is None:
            raise LogError(f"unknown conversation {session_id}", 404)
        events = list(self._repo.chat_events(found.id))
        return {**self._summary(found, events), "turn_list": turns(events)}


def turns(events: list[ChatEvent]) -> list[dict[str, Any]]:
    """Group a conversation's events into turns, in order."""
    out: list[dict[str, Any]] = []
    asked: list[tuple[str, Any]] = []  # permission requests still waiting for an answer
    for e in sorted(events, key=lambda e: e.seq):
        data = e.payload or {}
        if e.kind == "user" or not out:
            out.append({"at": _aware(e.created_at).isoformat(), "text": data.get("text") if e.kind == "user" else None,
                        "change": data.get("change"), "phase": data.get("phase"), "finished": False, "status": None,
                        "duration_ms": None, "usage": None, "model": None, "messages": [], "actions": [],
                        "counts": {"actions": 0, "denied": 0, "refused": 0, "auto": 0}})
            asked.clear()
            if e.kind == "user":
                continue
        turn, counts = out[-1], out[-1]["counts"]
        if e.kind == "finished":
            turn.update(finished=True, status=data.get("status"), duration_ms=data.get("duration_ms"), usage=data.get("usage"),
                        model=data.get("model"))
        elif e.kind in ("message", "error", "warning"):
            turn["messages"].append({"kind": e.kind, "text": str(data.get("text") or data.get("reason") or "")})
        elif e.kind == "question":
            turn["messages"].append({"kind": "question", "text": "\n".join(_questions(data))})
        elif e.kind == "answer":
            turn["messages"].append({"kind": "answer", "text": "\n".join(str(a) for a in (data.get("answers") or {}).values())})
        elif e.kind == "permission_request":
            asked.append((data.get("tool"), data.get("input")))
        elif e.kind in ("tool_call", "file_edit", "refused", "permission_answer"):
            action = {"kind": e.kind, "tool": data.get("tool"), "input": data.get("input"), "path": data.get("path")}
            if e.kind == "permission_answer":
                decision = data.get("decision")
                waited = (data.get("tool"), data.get("input")) in asked
                if waited:
                    asked.remove((data.get("tool"), data.get("input")))
                # asked and answered by the user, accepted by Accept All or an earlier "allow session", or ended by the engine
                by = "system" if data.get("why") else "auto" if decision == "auto" or not waited else "user"
                action.update(decision=decision, by=by)
                counts["denied"] += decision == "deny"
                counts["auto"] += by == "auto"
            else:
                counts["actions"] += e.kind != "refused"
                counts["refused"] += e.kind == "refused"
            turn["actions"].append(action)
    return out
