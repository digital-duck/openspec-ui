"""The Console's chat: one conversation and one running turn per repo, permission requests waiting for the user, and the log.

The engine owns the turns; a page only polls. Pending requests and "allow for this session" live in memory, so a restart
denies them. The log is passive: failing to store something warns the user and stops nothing.
"""

from __future__ import annotations

import asyncio
import json
import logging
import subprocess
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Optional

from . import actions, decisions
from .app_settings import AppSettings, Effective, SettingsError
from .agent.base import QUESTION_TOOL, ChatRunner, Reply, RunnerUnavailable, TurnRequest, agent_env
from .config import Settings
from .decisions import DecisionError
from .db.models import ChatEvent, ChatSession, ChatTurn, utcnow
from .destructive import looks_destructive
from .phase import applied, phase
from .prerequisites import blocked, ordered, prerequisites
from .roadmap import RoadmapError, RoadmapTool
from .runner.events import EventKind

log = logging.getLogger(__name__)
NOT_SAVED = "Part of this conversation could not be saved to the log."


class ChatError(RuntimeError):
    """The request cannot be done; the message is safe to show."""


class ChatBusy(ChatError):
    pass


def make_runner(settings: Settings, runner: Optional[str] = None) -> ChatRunner:
    """The runner for a turn: the one given (from the Settings page), else the engine's configured one."""
    runner = runner or settings.runner
    if runner == "cli":
        from .agent.cli_runner import CliRunner

        return CliRunner()
    if runner == "sdk":
        from .agent.sdk_runner import SdkRunner

        return SdkRunner()
    raise RunnerUnavailable(f"the runner is {runner!r}; set OPENSPEC_UI_RUNNER or choose it on the Settings page as 'cli' or 'sdk'.")


def sign_in_problem(binary: str = "claude") -> Optional[str]:
    """Why no turn can run on the user's sign-in, or None."""
    try:
        done = subprocess.run([binary, "auth", "status"], capture_output=True, text=True, timeout=30, env=agent_env())
        signed_in = json.loads(done.stdout)["loggedIn"]
    except FileNotFoundError:
        return f"`{binary}` is not on the engine's PATH."
    except (OSError, subprocess.SubprocessError, ValueError, KeyError, TypeError) as e:
        return f"cannot check the Claude Code sign-in: {e}"
    return None if signed_in else "Claude Code is not signed in. Run `claude` in a terminal and sign in with /login."


def _allow_key(tool: str, inp: dict[str, Any]) -> str:
    """"Allow for this session" covers the same tool with the same command or file."""
    what = inp.get("command") or inp.get("file_path") or json.dumps(inp, sort_keys=True)
    return f"{tool}\n{what}"


@dataclass
class _Pending:
    item: dict[str, Any]
    future: asyncio.Future


@dataclass
class _Queue:
    """Changes to apply one after another. In memory only: a restart drops it and nothing resumes it."""

    items: list[dict[str, str]]  # {"change", "state": waiting | running | done | failed | stopped | skipped | not_run}, "reason" if skipped
    active: bool = True
    cancelled: bool = False
    reason: Optional[str] = None
    task: Optional[asyncio.Task] = None


@dataclass
class _Live:
    """What is known about a repo only while the engine runs."""

    session: Optional[ChatSession] = None
    loaded: bool = False
    seq: int = -1
    running: bool = False
    asking: tuple[Optional[Path], Optional[str], str] = (None, None, "")  # the turn's OpenSpec root, change and phase
    folder: Optional[Path] = None  # the resolved code folder of the latest turn; what a busy repo holds
    runner: Optional[ChatRunner] = None
    task: Optional[asyncio.Task] = None
    pending: dict[str, _Pending] = field(default_factory=dict)
    allowed: set[str] = field(default_factory=set)
    accept_all: bool = False  # only ever set by the user; off again after a restart or a new conversation
    unsaved: list[ChatEvent] = field(default_factory=list)
    warning: Optional[str] = None
    queue: Optional[_Queue] = None


def queue_view(queue: Optional[_Queue]) -> Optional[dict[str, Any]]:
    if queue is None:
        return None
    started = sum(1 for i in queue.items if i["state"] not in ("waiting", "not_run"))
    return {"items": [dict(i) for i in queue.items], "position": started, "total": len(queue.items),
            "active": queue.active, "reason": queue.reason}


class ChatService:
    def __init__(self, repository, settings: Settings, roadmaps: RoadmapTool,
                 runner_factory: Optional[Callable[[], ChatRunner]] = None,
                 sign_in: Callable[[], Optional[str]] = sign_in_problem) -> None:
        self.repo, self.settings, self.roadmaps = repository, settings, roadmaps
        self._factory = runner_factory  # tests and the demo; otherwise the runner the settings name, made for each turn
        self.app_settings = AppSettings(settings)
        self._sign_in = sign_in
        self._repos: dict[str, _Live] = {}

    # --- the log

    def _live(self, repo: str) -> _Live:
        live = self._repos.setdefault(repo, _Live())
        if not live.loaded:
            try:
                live.session = self.repo.open_chat(self.settings.workspace_id, repo)
                live.seq = self.repo.last_chat_seq(live.session.id) if live.session else -1
                live.loaded = True
            except Exception:
                log.exception("cannot read the chat log")
                live.warning = "The log could not be read."
        return live

    def _record(self, repo: str, live: _Live, kind: str, payload: dict[str, Any]) -> None:
        live.seq += 1
        event = ChatEvent(session_id=live.session.id, user_id=self.settings.user_id, workspace_id=self.settings.workspace_id,
                          repo=repo, seq=live.seq, kind=kind, payload=payload, created_at=utcnow())
        try:
            self.repo.add_chat_event(event)
        except Exception:
            log.exception("cannot store a chat event")
            live.unsaved.append(event)
            live.warning = NOT_SAVED

    def _events(self, live: _Live, after: int) -> list[ChatEvent]:
        stored = []
        try:
            stored = list(self.repo.chat_events(live.session.id, after))
        except Exception:
            log.exception("cannot read the chat log")
        extra = [e for e in live.unsaved if e.session_id == live.session.id and e.seq > after]
        return sorted([*stored, *extra], key=lambda e: e.seq)

    def _messages(self, repo: str, live: _Live) -> list[tuple[str, Optional[str]]]:
        sent = []
        try:
            sent = self.repo.repo_chat_messages(self.settings.workspace_id, repo)
        except Exception:
            log.exception("cannot read the chat log")
        sent += [e.payload for e in live.unsaved if e.kind == "user"]
        return [(p.get("text", ""), p.get("change")) for p in sent]

    def _phase(self, repo: str, live: _Live, store: dict[str, Any], change: Optional[str]) -> str:
        return phase(Path(store["store"]), change, bool(change) and applied(change, self._messages(repo, live)))

    def _busy(self, repo: str) -> bool:
        live = self._repos.get(repo)
        return bool(live and (live.running or (live.queue and live.queue.active)))

    def _config(self) -> Effective:
        """The settings for a turn about to start; read again each time, so a choice applies from the next turn."""
        try:
            return self.app_settings.current()
        except SettingsError as e:
            raise ChatError(str(e)) from None

    def _check_room(self, repo: str, folder: Path, limit: int) -> None:
        """Refuse when the limit is reached or another repo holds this code folder. Runs with no await before the slot is
        taken, so two sends at once cannot both pass."""
        others = {r: l for r, l in self._repos.items() if r != repo and self._busy(r)}
        for other, live in others.items():
            f = live.folder
            if f and (f == folder or f.is_relative_to(folder) or folder.is_relative_to(f)):
                raise ChatBusy(f"The code folder is in use by {other!r}; wait for it or stop it first.")
        if len(others) >= limit:
            names = ", ".join(f"{r!r} (waiting for an answer)" if l.pending else repr(r) for r, l in sorted(others.items()))
            raise ChatBusy(f"{len(others)} turns are already running, the limit is {limit}: {names}. "
                           "Wait for one to finish or stop it.")

    # --- what a page asks

    async def view(self, repo: str, change: Optional[str] = None, after: int = -1) -> dict[str, Any]:
        store = await asyncio.to_thread(self.roadmaps.store, repo)
        live = self._live(repo)
        events = self._events(live, after) if live.session else []
        phase_now = self._phase(repo, live, store, change)
        return {
            "actions": actions.listed(repo, Path(store["store"]), change, phase_now, bool(live.session)),
            "repo": repo, "path": store["path"], "missing": store["missing"],
            "running": live.running or bool(live.queue and live.queue.active), "queue": queue_view(live.queue),
            "warning": live.warning, "change": change, "phase": phase_now, "accept_all": live.accept_all,
            "session": str(live.session.id) if live.session else None,
            "last_seq": live.seq if live.session else -1,
            "pending": [p.item for p in live.pending.values()], "decisions": self._decisions_summary(Path(store["store"])),
            "events": [{"seq": e.seq, "kind": e.kind, "data": e.payload, "at": e.created_at.isoformat()} for e in events],
        }

    @staticmethod
    def _decisions_summary(root: Path) -> dict[str, Any]:
        try:
            return {"pending": decisions.pending_count(root), "error": None}
        except DecisionError as e:
            return {"pending": 0, "error": str(e)}

    async def act(self, repo: str, action: str, change: Optional[str] = None, name: Optional[str] = None) -> dict[str, Any]:
        """A workflow button: send what it stands for."""
        store = await asyncio.to_thread(self.roadmaps.store, repo)
        try:
            message = actions.prompt(action, repo, Path(store["store"]), change, name)
        except ValueError as e:
            raise ChatError(str(e)) from None
        return await self.send(repo, message, change)

    async def send(self, repo: str, message: str, change: Optional[str] = None, _queued: bool = False) -> dict[str, Any]:
        message = message.strip()
        if not message:
            raise ChatError("Enter a message")
        store = await asyncio.to_thread(self.roadmaps.store, repo)
        if not store["path"] or store["missing"]:
            raise ChatError(f"No code folder is known for {repo!r}. Run `graph-store register <folder>`.")
        live = self._live(repo)
        if live.running or (not _queued and live.queue and live.queue.active):
            raise ChatBusy("A turn is already running for this repo")
        folder, config = Path(store["path"]).resolve(), self._config()
        self._check_room(repo, folder, config.max_turns)
        live.running, live.folder = True, folder  # taken before anything is awaited
        try:
            runner = self._factory() if self._factory else make_runner(self.settings, config.runner)
            problem = await asyncio.to_thread(self._sign_in)
            if problem:
                raise ChatError(problem)
            if live.session is None:
                live.session = ChatSession(user_id=self.settings.user_id, workspace_id=self.settings.workspace_id, repo=repo)
                live.seq, live.loaded = -1, True
                try:
                    self.repo.add_chat(live.session)
                except Exception:
                    log.exception("cannot store the conversation")
                    live.warning = NOT_SAVED
            current = self._phase(repo, live, store, change)
            if change and message.split()[0] == "/openspec-apply-change":
                current = self._phase_after_apply(repo, live, store, change, message)
            self._record(repo, live, "user", {"text": message, "change": change, "phase": current})
            code, root = Path(store["path"]).resolve(), Path(store["store"]).resolve()
            selected = f"the selected change is `{change}`" if change else "no change is selected"
            request = TurnRequest(cwd=code, prompt=f"{message}\n\n[Console: {selected}; phase {current}]",
                                  session_id=live.session.agent_session_id, model=config.model, effort=config.effort,
                                  add_dirs=() if root.is_relative_to(code) else (root,))
            live.runner, live.asking = runner, (root, change, current)
            live.task = asyncio.create_task(self._drive(repo, live, runner, request, change, current))
        except BaseException:
            live.running = False
            raise
        return {"started": True}

    async def apply_many(self, repo: str, changes: list[str]) -> dict[str, Any]:
        """Apply the given in-progress changes one after another, each in a new conversation and after those it must
        start after. A change whose prerequisite is not done is skipped. The first turn that does not finish ends the queue. Accept All, if the user turned it on, stays on."""
        names = list(dict.fromkeys(c.strip() for c in changes if c.strip()))
        if not names:
            raise ChatError("Tick at least one change")
        store = await asyncio.to_thread(self.roadmaps.store, repo)
        if not store["path"] or store["missing"]:
            raise ChatError(f"No code folder is known for {repo!r}. Run `graph-store register <folder>`.")
        try:
            found = await asyncio.to_thread(self.roadmaps.read, repo)
        except RoadmapError as e:
            raise ChatError(str(e)) from None
        active = {c["change"] for c in (found["roadmap"] or {}).get("changes", []) if c["state"] == "active"}
        if not found["generated"] or any(n not in active for n in names):
            raise ChatError("Only changes that are in progress can be applied together: "
                            + ", ".join(n for n in names if n not in active))
        live = self._live(repo)
        if live.running or (live.queue and live.queue.active):  # checked after the awaits above, so nothing slips in
            raise ChatBusy("A turn is already running for this repo")
        folder = Path(store["path"]).resolve()
        self._check_room(repo, folder, self._config().max_turns)
        live.folder = folder
        root = Path(store["store"])
        names = ordered(names, {n: prerequisites(root, n) for n in names})
        live.queue = queue = _Queue([{"change": n, "state": "waiting"} for n in names])
        queue.task = asyncio.create_task(self._run_queue(repo, live, queue, root))
        return {"started": True, "queue": queue_view(queue)}

    async def _run_queue(self, repo: str, live: _Live, queue: _Queue, root: Path) -> None:
        try:
            for item in queue.items:
                if queue.cancelled:
                    queue.reason = queue.reason or "stopped by the user"
                    break
                # looked up now, not at the start: an earlier turn of this queue may have finished the prerequisite
                if why := blocked(root, item["change"], [i["change"] for i in queue.items]):
                    item["state"], item["reason"] = "skipped", why
                    continue
                item["state"] = "running"
                try:
                    message = actions.prompt("apply", repo, root, item["change"])
                    self.new_conversation(repo, _queued=True)
                    await self.send(repo, message, item["change"], _queued=True)
                except ChatError as e:
                    item["state"], queue.reason = "failed", str(e)
                    break
                status = await live.task
                item["state"] = {"done": "done", "stopped": "stopped"}.get(status, "failed")
                if item["state"] != "done":
                    queue.reason = f"{item['change']}: the turn {'was stopped' if status == 'stopped' else 'failed'}"
                    break
        except Exception as e:
            log.exception("the queue failed")
            queue.reason = f"{type(e).__name__}: {e}"
            for item in queue.items:
                if item["state"] == "running":
                    item["state"] = "failed"
        finally:
            for item in queue.items:
                if item["state"] == "waiting":
                    item["state"] = "not_run"
            queue.active = False

    def _phase_after_apply(self, repo, live, store, change, message) -> str:
        sent = [*self._messages(repo, live), (message, change)]
        return phase(Path(store["store"]), change, applied(change, sent))

    async def _drive(self, repo: str, live: _Live, runner: ChatRunner, request: TurnRequest,
                     change: Optional[str], sent_phase: str) -> str:
        """Runs the turn; returns how it ended: done | stopped | error."""
        started = time.monotonic()
        result: dict[str, Any] = {}
        try:
            async for event in runner.run_turn(request, lambda tool, inp: self._ask(repo, live, tool, inp)):
                if event.kind is EventKind.FINISHED:
                    result = event.data
                else:
                    data = event.data
                    if event.kind is EventKind.ERROR and (request.model or request.effort):
                        data = {**data, "reason": f"{data.get('reason')} (model and effort set on the Settings page: "
                                                  f"{request.model or 'default'}, {request.effort or 'default'})"}
                    self._record(repo, live, event.kind.value, data)
        except Exception as e:
            log.exception("the agent turn failed")
            self._record(repo, live, EventKind.ERROR.value, {"reason": f"{type(e).__name__}: {e}"})
        finally:
            try:
                self._finish(repo, live, runner, result, change, sent_phase, int((time.monotonic() - started) * 1000))
                await asyncio.to_thread(self.roadmaps.refresh, repo)  # so the page shows what the turn changed
            except RoadmapError as e:
                self._record(repo, live, "warning", {"reason": f"The documents view could not be refreshed: {e}"})
            except Exception:
                log.exception("cannot close the turn")
            finally:
                live.running, live.runner = False, None
        return result.get("status", "error")

    def _finish(self, repo, live, runner, result, change, sent_phase, elapsed_ms) -> None:
        self._release(repo, live, "the turn ended")
        status = result.get("status", "error")
        usage = result.get("usage") or {}
        duration = result.get("duration_ms")
        duration = elapsed_ms if duration is None else duration
        if result.get("session_id"):
            live.session.agent_session_id = result["session_id"]
        self._record(repo, live, EventKind.FINISHED.value, {"status": status, "duration_ms": duration, "usage": result.get("usage"),
                                                            **({"model": result["model"]} if result.get("model") else {})})
        try:
            self.repo.save_chat(live.session)
            self.repo.add_chat_turn(ChatTurn(
                session_id=live.session.id, user_id=self.settings.user_id, workspace_id=self.settings.workspace_id, repo=repo,
                change_name=change, phase=sent_phase, runner=runner.name, status=status, duration_ms=duration,
                input_tokens=usage.get("input"), output_tokens=usage.get("output"),
                cache_read_tokens=usage.get("cache_read"), cache_write_tokens=usage.get("cache_write")))
        except Exception:
            log.exception("cannot store the turn")
            live.warning = NOT_SAVED

    # --- permission requests and questions

    async def _ask(self, repo: str, live: _Live, tool: str, inp: dict[str, Any]) -> Reply:
        question = tool == QUESTION_TOOL
        destructive = None if question else looks_destructive(tool, inp)
        if not question:
            # Accept All never answers what looks destructive; "allow session" is the user's yes to this very command
            decision = ("session" if _allow_key(tool, inp) in live.allowed
                        else "auto" if live.accept_all and not destructive else None)
            if decision:
                self._record(repo, live, "permission_answer", {"tool": tool, "input": inp, "decision": decision})
                return Reply(True)
        ask_id = uuid.uuid4().hex
        item = ({"id": ask_id, "kind": "question", "questions": inp.get("questions") or []} if question
                else {"id": ask_id, "kind": "permission", "tool": tool, "input": inp, "destructive": destructive})
        pending = live.pending[ask_id] = _Pending(item, asyncio.get_running_loop().create_future())
        self._record(repo, live, "question" if question else "permission_request", item)
        if question:  # a permission request is not a decision about the work: it is only logged
            root, change, stage = live.asking
            try:
                decisions.ask(root, ask_id, item["questions"], change, stage, str(live.session.id))
            except DecisionError as e:  # the user can still answer in the chat
                live.warning = f"A question could not be recorded as a decision: {e}"
        try:
            answer = await pending.future
        finally:
            live.pending.pop(ask_id, None)
        if question:
            if answer is None:
                return Reply(False, message="the user did not answer")
            return Reply(True, updated_input={**inp, "answers": answer})
        if answer == "session":
            live.allowed.add(_allow_key(tool, inp))
        return Reply(answer in ("once", "session", "auto"), message="the user denied this")

    def answer(self, repo: str, ask_id: str, decision: Optional[str] = None,
               answers: Optional[dict[str, str]] = None) -> dict[str, Any]:
        live = self._repos.get(repo)
        pending = live.pending.get(ask_id) if live else None
        if pending is None or pending.future.done():
            raise ChatError("Nothing is waiting for that answer any more")
        item = pending.item
        if item["kind"] == "question":
            answers = self._full_answers(item["questions"], answers)
            try:
                decisions.resolve(live.asking[0], ask_id, answers, self.settings.user_id)
            except DecisionError as e:  # the agent still gets the answer
                live.warning = f"An answer could not be recorded as a decision: {e}"
            self._record(repo, live, "answer", {"answers": answers})
            pending.future.set_result(answers)
        else:
            if decision not in ("once", "session", "deny"):
                raise ChatError("Choose once, session or deny")
            self._record(repo, live, "permission_answer", {"tool": item["tool"], "input": item["input"], "decision": decision})
            pending.future.set_result(decision)
        live.pending.pop(ask_id, None)
        return {"answered": True}

    @staticmethod
    def _full_answers(questions: list[dict[str, Any]], answers: Optional[dict[str, str]]) -> dict[str, str]:
        wanted = [q.get("question") for q in questions]
        if not answers or any(not str(answers.get(q, "")).strip() for q in wanted):
            raise ChatError("Answer every question")
        return {q: answers[q] for q in wanted}

    # --- decisions

    async def decisions(self, repo: str) -> dict[str, Any]:
        root = Path((await asyncio.to_thread(self.roadmaps.store, repo))["store"])
        try:
            entries, error = decisions.listed(root), None
        except DecisionError as e:
            entries, error = [], str(e)
        return {"repo": repo, "path": str(decisions.file_of(root)), "error": error, "entries": entries,
                "pending": sum(e["status"] == decisions.PENDING for e in entries)}

    async def decide(self, repo: str, decision_id: str, answers: Optional[dict[str, str]]) -> dict[str, Any]:
        """Answer a pending decision. A turn that waits for it goes on. If none does (it was stopped, or the engine
        restarted), the answer is sent as the next message. One written outside the Console is only recorded."""
        root = Path((await asyncio.to_thread(self.roadmaps.store, repo))["store"])
        live = self._live(repo)
        if decision_id in live.pending:
            return {**self.answer(repo, decision_id, answers=answers), "sent": True}
        entry = decisions.pending(root, decision_id)
        answers = self._full_answers(entry["questions"], answers)
        sent = bool(entry["conversation"])
        if sent:  # first, so an answer the agent cannot get now stays pending
            await self.send(repo, actions.late_answer(entry, answers), entry["change"])
        decisions.resolve(root, decision_id, answers, self.settings.user_id)
        return {"answered": True, "sent": sent}

    async def _document(self, repo: str, change: str, document: str) -> dict[str, Any]:
        found = await asyncio.to_thread(self.roadmaps.documents, repo, "change", change)
        wanted = next((d for d in found["documents"] if d["label"] == document and d["text"] is not None), None)
        if wanted is None:
            raise ChatError(f"{change} has no {document} document; click Refresh")
        return wanted

    async def approve(self, repo: str, change: str, document: str, mark: str) -> dict[str, Any]:
        """Approve one document as the user saw it. Nothing waits for an approval."""
        if not decisions.approvable(document):
            raise ChatError(f"{document} is not a document to approve")
        store = await asyncio.to_thread(self.roadmaps.store, repo)
        found = await self._document(repo, change, document)
        if decisions.fingerprint(found["text"]) != mark:
            raise ChatError(f"The {document} changed since this page showed it. Read it again before approving.")
        root = Path(store["store"])
        decisions.approve(root, change, document, self._phase(repo, self._live(repo), store, change), mark, self.settings.user_id)
        return {"approved": True}

    async def request_change(self, repo: str, change: str, document: str, comment: str) -> dict[str, Any]:
        store = await asyncio.to_thread(self.roadmaps.store, repo)
        found = await self._document(repo, change, document)
        try:
            message = actions.change_request(repo, Path(store["store"]), change, document, found["path"], comment)
        except ValueError as e:
            raise ChatError(str(e)) from None
        return await self.send(repo, message, change)

    async def documents(self, repo: str, kind: str, name: str) -> dict[str, Any]:
        """The documents of a change or spec; those of a change that can be approved say whether they are."""
        found = await asyncio.to_thread(self.roadmaps.documents, repo, kind, name)
        found["decisions_error"] = None
        if kind == "change":
            root = Path((await asyncio.to_thread(self.roadmaps.store, repo))["store"])
            for d in found["documents"]:
                if d["text"] is None or not decisions.approvable(d["label"]):
                    continue
                d["fingerprint"], d["approval"] = decisions.fingerprint(d["text"]), None
                try:
                    d["approval"] = decisions.approval(root, name, d["label"], d["fingerprint"])
                except DecisionError as e:
                    found["decisions_error"] = str(e)
        return found

    async def accept_all(self, repo: str, on: bool) -> dict[str, Any]:
        """Allow the permission requests of this conversation without asking. Questions, and calls that look
        destructive, still wait for the user."""
        await asyncio.to_thread(self.roadmaps.store, repo)
        live = self._live(repo)
        live.accept_all = on
        if on:  # what is waiting now is accepted too
            for ask_id, pending in list(live.pending.items()):
                if pending.item["kind"] == "permission" and not pending.item["destructive"] and not pending.future.done():
                    self._record(repo, live, "permission_answer",
                                 {"tool": pending.item["tool"], "input": pending.item["input"], "decision": "auto"})
                    pending.future.set_result("auto")
                    live.pending.pop(ask_id, None)
        return {"accept_all": on}

    def _release(self, repo: str, live: _Live, why: str) -> None:
        """Deny whatever is still waiting."""
        for pending in list(live.pending.values()):
            if pending.future.done():
                continue
            if pending.item["kind"] == "permission":
                self._record(repo, live, "permission_answer",
                             {"tool": pending.item["tool"], "input": pending.item["input"], "decision": "deny", "why": why})
                pending.future.set_result("deny")
            else:
                pending.future.set_result(None)
        live.pending.clear()

    # --- ending things

    async def stop(self, repo: str) -> dict[str, Any]:
        live = self._repos.get(repo)
        queued = bool(live and live.queue and live.queue.active)
        if queued:
            live.queue.cancelled = True  # the rest of the queue does not start
        if not live or not live.running or live.runner is None:
            return {"stopping": queued}
        runner = live.runner
        stopping = asyncio.create_task(runner.cancel())  # marks it stopped before the waiting requests are released
        await asyncio.sleep(0)
        self._release(repo, live, "the turn was stopped")
        await stopping
        return {"stopping": True}

    def new_conversation(self, repo: str, _queued: bool = False) -> dict[str, Any]:
        live = self._live(repo)
        if live.running or (not _queued and live.queue and live.queue.active):
            raise ChatBusy("Stop the running turn first")
        if live.session:
            live.session.closed = True
            try:
                self.repo.save_chat(live.session)
            except Exception:
                log.exception("cannot close the conversation")
                raise ChatError("The log could not be written, so the old conversation stays open")
        live.session, live.seq, live.warning = None, -1, None
        live.allowed.clear()
        if not _queued:  # a queue goes through several conversations on the user's one yes
            live.accept_all = False
        return {"new": True}

    async def shutdown(self) -> None:
        for repo, live in list(self._repos.items()):
            if live.running:
                await self.stop(repo)
                if live.task:
                    await asyncio.wait([live.task], timeout=10)
            elif live.queue and live.queue.active:
                live.queue.cancelled = True
            if live.queue and live.queue.task:
                await asyncio.wait([live.queue.task], timeout=10)
