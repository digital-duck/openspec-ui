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
from fastapi.responses import JSONResponse, StreamingResponse
from pydantic import BaseModel

from .agent.base import RunnerUnavailable
from .audit import reindex_change
from .chat import ChatBusy, ChatError, ChatService
from .chatlog import ChatLog, LogError
from .db.models import Decision, Run
from .engine import Engine, GateError
from .openspec_cli import OpenSpecError
from .review import artifacts_for, diff_for, evidence_out
from .roadmap import RoadmapError, RoadmapTool
from .runner.worktree import GitError
from .trace import render_trace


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


class AcceptAllIn(BaseModel):
    repo: str
    on: bool


class ReplyIn(BaseModel):
    repo: str
    id: str
    decision: Optional[str] = None
    answers: Optional[dict[str, str]] = None


class NewRun(BaseModel):
    change_name: str
    intent: Optional[str] = None


class DecisionIn(BaseModel):
    gate: str
    type: str
    comment: Optional[str] = None
    user_id: Optional[str] = None


class AnswerIn(BaseModel):
    answer: str
    user_id: Optional[str] = None


class RepoIn(BaseModel):
    repo: str


class SnapshotIn(BaseModel):
    repo: str
    name: str


def run_out(r: Run) -> dict[str, Any]:
    return {
        "id": str(r.id), "change_name": r.change_name, "state": r.state, "pending_gate": r.pending_gate,
        "pending_question": r.pending_question and {k: v for k, v in r.pending_question.items() if k != "answer"},
        "branch": r.branch, "worktree_path": r.worktree_path, "intent": r.intent,
        "created_at": r.created_at.isoformat(), "updated_at": r.updated_at.isoformat(),
    }


def decision_out(d: Decision) -> dict[str, Any]:
    return {
        "id": str(d.id), "gate": d.gate, "type": d.type, "comment": d.comment, "user_id": d.user_id,
        "at": d.created_at.isoformat(), "file": d.file_path, "commit_sha": d.commit_sha,
        "evidence_id": d.evidence_id and str(d.evidence_id),
    }


def _host(value: str) -> Optional[str]:
    try:
        return urlsplit(value).hostname
    except ValueError:
        return None


def create_app(engine: Engine, chat: Optional[ChatService] = None) -> FastAPI:
    roadmaps = chat.roadmaps if chat else RoadmapTool(engine.settings.graph_store_binary)
    chat = chat or ChatService(engine.repo, engine.settings, roadmaps)
    chatlog = ChatLog(engine.repo, engine.settings.workspace_id)

    @asynccontextmanager
    async def lifespan(_):
        yield
        await chat.shutdown()  # no agent process outlives the engine

    app = FastAPI(title="openspec-ui engine", version="0.1.0", lifespan=lifespan)
    tasks: dict[uuid.UUID, asyncio.Task] = {}

    @app.middleware("http")
    async def local_only(request: Request, call_next):
        origin = request.headers.get("origin")
        if _host("//" + request.headers.get("host", "")) not in LOCAL_HOSTS or (origin and _host(origin) not in LOCAL_HOSTS):
            return JSONResponse({"detail": "the engine only serves this machine"}, status_code=403)
        return await call_next(request)

    @app.exception_handler(ChatError)
    async def _chat_error(_, exc: ChatError):
        return JSONResponse({"detail": str(exc)}, status_code=409 if isinstance(exc, ChatBusy) else 422)

    def _run(run_id: str) -> Run:
        try:
            return engine.get_run(uuid.UUID(run_id))
        except (GateError, ValueError):
            raise HTTPException(404, f"unknown run {run_id}")

    @app.exception_handler(LogError)
    async def _log_error(_, exc: LogError):
        return JSONResponse({"detail": str(exc)}, status_code=exc.status)

    @app.exception_handler(GateError)
    async def _gate_error(_, exc: GateError):
        from fastapi.responses import JSONResponse
        return JSONResponse({"detail": str(exc)}, status_code=409)

    @app.exception_handler(RunnerUnavailable)
    @app.exception_handler(RoadmapError)
    @app.exception_handler(OpenSpecError)
    @app.exception_handler(GitError)
    async def _env_error(_, exc: Exception):
        from fastapi.responses import JSONResponse
        return JSONResponse({"detail": str(exc)}, status_code=422)

    @app.post("/runs", status_code=201)
    def create_run(body: NewRun):
        return run_out(engine.create_run(body.change_name, body.intent))

    @app.get("/runs")
    def list_runs():
        return [run_out(r) for r in engine.repo.list_runs(engine.settings.workspace_id)]

    @app.get("/runs/{run_id}")
    def get_run(run_id: str):
        return run_out(_run(run_id))

    @app.post("/runs/{run_id}/advance", status_code=202)
    async def advance(run_id: str, wait: bool = False):
        run = _run(run_id)
        if run.state not in ("idle", "failed"):
            raise GateError(f"run cannot advance from state {run.state!r}")
        if wait:
            return run_out(await engine.advance(run.id))
        task = asyncio.create_task(engine.advance(run.id))
        tasks[run.id] = task
        await asyncio.sleep(0)  # let the task flip the state to 'running'
        return run_out(engine.get_run(run.id))

    @app.get("/runs/{run_id}/gate")
    def pending_gate(run_id: str):
        r = _run(run_id)
        return {"state": r.state, "pending_gate": r.pending_gate,
                "question": run_out(r)["pending_question"]}

    @app.get("/runs/{run_id}/events")
    def events(run_id: str, after: int = Query(-1)):
        r = _run(run_id)
        return render_trace(engine.repo.list_events(r.id, after_seq=after))

    @app.get("/runs/{run_id}/events/stream")
    async def stream(run_id: str, after: int = Query(-1)):
        r = _run(run_id)

        async def gen():
            last = after
            while True:
                for e in engine.repo.list_events(r.id, after_seq=last):
                    last = e.seq
                    yield f"event: trace\ndata: {json.dumps({'seq': e.seq, 'stage': e.stage, 'kind': e.kind, 'data': e.payload})}\n\n"
                state = engine.get_run(r.id)
                if state.state != "running":
                    yield f"event: state\ndata: {json.dumps(run_out(state))}\n\n"
                    return
                await asyncio.sleep(0.3)

        return StreamingResponse(gen(), media_type="text/event-stream")

    @app.get("/runs/{run_id}/decisions")
    def decisions(run_id: str):
        return [decision_out(d) for d in engine.repo.list_decisions(_run(run_id).id)]

    @app.get("/runs/{run_id}/artifacts")
    def artifacts(run_id: str):
        return artifacts_for(_run(run_id))

    @app.get("/runs/{run_id}/diff")
    def diff(run_id: str):
        return diff_for(_run(run_id))

    @app.get("/runs/{run_id}/evidence")
    def evidence(run_id: str):
        return [evidence_out(e) for e in engine.repo.list_test_evidence(_run(run_id).id)]

    @app.post("/runs/{run_id}/decisions", status_code=201)
    def decide(run_id: str, body: DecisionIn):
        r = _run(run_id)
        return decision_out(engine.submit_decision(r.id, body.gate, body.type, body.comment, body.user_id))

    @app.post("/runs/{run_id}/answer", status_code=201)
    def answer(run_id: str, body: AnswerIn):
        r = _run(run_id)
        return decision_out(engine.answer_question(r.id, body.answer, body.user_id))

    @app.post("/runs/{run_id}/cancel")
    async def cancel(run_id: str):
        r = _run(run_id)
        await engine.cancel(r.id)
        return {"cancelling": True}

    @app.post("/runs/{run_id}/reindex")
    def reindex(run_id: str):
        r = _run(run_id)
        rep = reindex_change(engine.repo, Path(r.worktree_path) / "openspec" / "changes" / r.change_name)
        return rep.__dict__

    # roadmaps: reading never writes; only refresh and snapshot run a generating command
    @app.get("/roadmap/repos")
    def roadmap_repos(fresh: bool = False):
        return roadmaps.repos(engine.settings.target_repo, fresh)

    @app.get("/roadmap")
    def roadmap(repo: str):
        return roadmaps.read(repo)

    @app.get("/roadmap/document")
    def roadmap_document(repo: str, kind: str, name: str):
        return roadmaps.documents(repo, kind, name)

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

    @app.post("/chat/accept-all")
    async def chat_accept_all(body: AcceptAllIn):
        return await chat.accept_all(body.repo, body.on)

    @app.post("/chat/action", status_code=202)
    async def chat_action(body: ActionIn):
        return await chat.act(body.repo, body.action, body.change, body.name)

    @app.post("/chat/send", status_code=202)
    async def chat_send(body: SendIn):
        return await chat.send(body.repo, body.message, body.change)

    @app.post("/chat/answer")
    async def chat_answer(body: ReplyIn):
        return chat.answer(body.repo, body.id, body.decision, body.answers)

    @app.post("/chat/stop")
    async def chat_stop(body: RepoIn):
        return await chat.stop(body.repo)

    @app.post("/chat/new")
    async def chat_new(body: RepoIn):
        return chat.new_conversation(body.repo)

    # the Chat Log: reading only
    @app.get("/log/sessions")
    def log_sessions(repo: Optional[str] = None, change: Optional[str] = None, since: Optional[str] = None,
                     q: Optional[str] = None):
        return chatlog.sessions(repo, change, since, q)

    @app.get("/log/sessions/{session_id}")
    def log_session(session_id: str):
        return chatlog.session(session_id)

    return app
