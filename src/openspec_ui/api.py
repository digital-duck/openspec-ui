"""HTTP API over the engine. Thin: no business rules live here (UIs are replaceable)."""

from __future__ import annotations

import asyncio
import json
import uuid
from contextlib import asynccontextmanager
from urllib.parse import urlsplit
from pathlib import Path
from typing import Any, Optional

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from .agent.base import RunnerUnavailable
from .app_settings import KEYS, SettingsError, agents
from .chat import ChatBusy, ChatError, ChatService
from .chatlog import ChatLog, LogError
from .config import Settings
from .decisions import DecisionError
from .roadmap import RoadmapError, RoadmapTool


# The engine is for this machine only: the names a request may address it by, and pages that may call it.
LOCAL_HOSTS = {"127.0.0.1", "localhost", "::1"}


class SendIn(BaseModel):
    repo: str
    message: str
    change: Optional[str] = None


class ActionIn(BaseModel):
    repo: str
    action: str
    change: Optional[str] = None
    name: Optional[str] = None  # the change an exploration is saved into


class BatchIn(BaseModel):
    repo: str
    changes: list[str]
    change: Optional[str] = None  # the selected one: its conversation says whether Accept All is on
    action: str = "apply"  # apply | archive: what to do with the ticked changes of the matching state


class AcceptAllIn(BaseModel):
    repo: str
    on: bool
    change: Optional[str] = None


class ConversationIn(BaseModel):
    """A repo's conversation, or that of a change where changes have their own."""

    repo: str
    change: Optional[str] = None


class RemoveWorktreeIn(BaseModel):
    repo: str
    change: str
    seen: list[str]  # the files the user was told would be lost


class ReplyIn(BaseModel):
    repo: str
    id: str
    decision: Optional[str] = None
    answers: Optional[dict[str, str]] = None


class DecideIn(BaseModel):
    repo: str
    id: str
    answers: Optional[dict[str, str]] = None


class ApproveIn(BaseModel):
    """One document; there is no approval of several."""

    repo: str
    change: str
    document: str
    fingerprint: str  # of the text the user saw


class RequestChangeIn(BaseModel):
    repo: str
    change: str
    document: str
    comment: str


class RepoIn(BaseModel):
    repo: str


class SnapshotIn(BaseModel):
    repo: str
    name: str


class SettingsIn(BaseModel):
    """Only the settings sent are changed; null puts one back to its default."""

    runner: Optional[str] = None
    model: Optional[str] = None
    effort: Optional[str] = None
    max_turns: Optional[int] = None


def _host(value: str) -> Optional[str]:
    try:
        return urlsplit(value).hostname
    except ValueError:
        return None


def create_app(repo, settings: Settings, chat: Optional[ChatService] = None) -> FastAPI:
    roadmaps = chat.roadmaps if chat else RoadmapTool(settings.store_command, store_dir=settings.store_dirs, default=settings.store_command_is_default)
    chat = chat or ChatService(repo, settings, roadmaps)
    chatlog = ChatLog(repo, settings.workspace_id)

    @asynccontextmanager
    async def lifespan(_):
        yield
        await chat.shutdown()  # no agent process outlives the engine

    app = FastAPI(title="openspec-ui engine", version="0.1.0", lifespan=lifespan)

    @app.middleware("http")
    async def local_only(request: Request, call_next):
        origin = request.headers.get("origin")
        if _host("//" + request.headers.get("host", "")) not in LOCAL_HOSTS or (origin and _host(origin) not in LOCAL_HOSTS):
            return JSONResponse({"detail": "the engine only serves this machine"}, status_code=403)
        return await call_next(request)

    @app.exception_handler(ChatError)
    async def _chat_error(_, exc: ChatError):
        return JSONResponse({"detail": str(exc)}, status_code=409 if isinstance(exc, ChatBusy) else 422)

    @app.exception_handler(LogError)
    async def _log_error(_, exc: LogError):
        return JSONResponse({"detail": str(exc)}, status_code=exc.status)

    @app.exception_handler(DecisionError)
    @app.exception_handler(SettingsError)
    @app.exception_handler(RunnerUnavailable)
    @app.exception_handler(RoadmapError)
    async def _env_error(_, exc: Exception):
        return JSONResponse({"detail": str(exc)}, status_code=422)

    # roadmaps: reading never writes; only refresh and snapshot run a generating command
    @app.get("/roadmap/repos")
    def roadmap_repos(fresh: bool = False):
        return roadmaps.repos(fresh)

    @app.get("/roadmap/tool")
    def roadmap_tool():
        """Which store command and checkout are in force (no subprocess, so pages may ask often)."""
        return roadmaps.info()

    @app.get("/roadmap")
    def roadmap(repo: str):
        return roadmaps.read(repo)

    @app.get("/roadmap/document")
    async def roadmap_document(repo: str, kind: str, name: str):
        return await chat.documents(repo, kind, name)

    @app.post("/roadmap/refresh")
    def refresh_roadmap(body: RepoIn):
        return roadmaps.refresh(body.repo)

    @app.post("/roadmap/snapshot", status_code=201)
    def snapshot_roadmap(body: SnapshotIn):
        return roadmaps.snapshot(body.repo, body.name)

    # the Console's chat; async, so turns and their pending requests are only touched on the event loop
    @app.get("/chat")
    async def chat_view(repo: str, change: Optional[str] = None, after: int = Query(-1)):
        return await chat.view(repo, change, after)

    @app.post("/chat/sync-now")
    async def chat_sync_now(body: AcceptAllIn):
        return await chat.sync_now(body.repo, body.on, body.change)

    @app.post("/chat/accept-all")
    async def chat_accept_all(body: AcceptAllIn):
        return await chat.accept_all(body.repo, body.on, body.change)

    @app.post("/chat/action", status_code=202)
    async def chat_action(body: ActionIn):
        return await chat.act(body.repo, body.action, body.change, body.name)

    @app.post("/chat/batch", status_code=202)
    async def chat_batch(body: BatchIn):
        return await chat.batch(body.repo, body.action, body.changes, body.change)

    @app.post("/chat/send", status_code=202)
    async def chat_send(body: SendIn):
        return await chat.send(body.repo, body.message, body.change)

    @app.post("/chat/answer")
    async def chat_answer(body: ReplyIn):
        return chat.answer(body.repo, body.id, body.decision, body.answers)

    @app.post("/chat/stop")
    async def chat_stop(body: ConversationIn):
        return await chat.stop(body.repo, body.change)

    @app.post("/chat/new")
    async def chat_new(body: ConversationIn):
        return await chat.new_conversation(body.repo, body.change)

    # the worktree of an archived change
    @app.get("/worktree/check")
    async def worktree_check(repo: str, change: str):
        return await chat.worktree_check(repo, change)

    @app.post("/worktree/remove")
    async def worktree_remove(body: RemoveWorktreeIn):
        return await chat.worktree_remove(body.repo, body.change, body.seen)

    # decisions: kept in the repo's `openspec/decisions.yaml`
    @app.get("/decisions")
    async def get_decisions(repo: str):
        return await chat.decisions(repo)

    @app.post("/decisions/answer")
    async def decide(body: DecideIn):
        return await chat.decide(body.repo, body.id, body.answers)

    @app.post("/decisions/approve", status_code=201)
    async def approve(body: ApproveIn):
        return await chat.approve(body.repo, body.change, body.document, body.fingerprint)

    @app.post("/chat/request-change", status_code=202)
    async def request_change(body: RequestChangeIn):
        return await chat.request_change(body.repo, body.change, body.document, body.comment)

    # the Settings page: what is in force and where it comes from, and the choices the engine offers
    @app.get("/settings")
    def get_settings():
        app_settings = chat.app_settings
        error, values = None, None
        try:
            values = app_settings.values()
        except SettingsError as e:
            error = str(e)
        problem = chat._sign_in()
        return {"values": values, "error": error, "file": str(app_settings.path), "choices": app_settings.choices(),
                "agents": agents(), "store": roadmaps.info(version=True), "sign_in": {"ok": problem is None, "problem": problem}}

    @app.put("/settings")
    def put_settings(body: SettingsIn):
        changes = {k: getattr(body, k) for k in body.model_fields_set if k in KEYS}
        chat.app_settings.update(changes)
        return get_settings()

    # the Chat Log: reading only
    @app.get("/log/sessions")
    def log_sessions(repo: Optional[str] = None, change: Optional[str] = None, since: Optional[str] = None,
                     q: Optional[str] = None, store: Optional[str] = None):
        only = {r["value"] for r in roadmaps.repos() if r["checkout"] == store} if store else None
        return chatlog.sessions(repo, change, since, q, only)

    @app.get("/log/sessions/{session_id}")
    def log_session(session_id: str):
        return chatlog.session(session_id)

    return app
