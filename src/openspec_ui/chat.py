"""The Console's chat: conversations with one running turn each, permission requests waiting for the user, and the log.

A repo has one conversation. Where its changes have their own worktrees (see `worktrees`), each change has one too, and turns of
different changes run side by side. A conversation and what is known about it is a `_Live`; `_slot` says which one a request is for.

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

from . import actions, decisions, worktrees
from .app_settings import AppSettings, Effective, SettingsError
from .agent.base import QUESTION_TOOL, ChatRunner, Reply, RunnerUnavailable, TurnRequest, agent_env
from .config import Settings
from .decisions import DecisionError
from .db.models import ChatEvent, ChatSession, ChatTurn, utcnow
from .destructive import looks_destructive
from .phase import ARCHIVE_COMMAND, applied, change_state, phase
from .prerequisites import blocked, ordered, prerequisites
from .roadmap import RoadmapError, RoadmapTool
from .runner.events import EventKind
from .worktrees import WorktreeError

log = logging.getLogger(__name__)
BATCH_KINDS = {"apply": ("active", "in progress"), "archive": ("complete", "ready to archive")}  # action -> the state it acts on
BATCH_WORDS = {"active": "in progress", "complete": "ready to archive", "planned": "planned", "archived": "archived"}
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

    items: list[dict[str, Any]]  # {"change", "state": waiting | running | done | failed | stopped | skipped | not_run}, "reason" if skipped, "excluded" if it was ticked but is not of the queue's kind
    action: str = "apply"  # apply | archive: what each turn of the queue asks the agent to do
    active: bool = True
    cancelled: bool = False
    reason: Optional[str] = None
    task: Optional[asyncio.Task] = None
    folder: Optional[Path] = None  # the code folder it holds between turns; None when each change has its own
    accept_all: bool = False  # the user's yes, carried from one change's conversation to the next
    sync_now: bool = False  # likewise: the user's answer to an archive's sync question

    def holds(self, change: Optional[str]) -> bool:
        """Whether the change is being applied or still to come."""
        return self.active and any(i["change"] == change and i["state"] in ("waiting", "running") for i in self.items)


@dataclass
class _Live:
    """What is known about a conversation only while the engine runs."""

    repo: str = ""
    change: Optional[str] = None  # None: the repo's own conversation
    session: Optional[ChatSession] = None
    loaded: bool = False
    seq: int = -1
    running: bool = False
    asking: tuple[Optional[Path], Optional[str], str] = (None, None, "")  # the turn's OpenSpec root, change and phase
    folder: Optional[Path] = None  # the resolved code folder of the latest turn; what a running one holds
    archiving: Optional[Path] = None  # the OpenSpec root whose main specs the running turn may write
    stop_asked: bool = False
    runner: Optional[ChatRunner] = None
    task: Optional[asyncio.Task] = None
    pending: dict[str, _Pending] = field(default_factory=dict)
    allowed: set[str] = field(default_factory=set)
    accept_all: bool = False  # only ever set by the user; off again after a restart or a new conversation
    sync_now: bool = False  # the same, for the sync question of an Archive
    unsaved: list[ChatEvent] = field(default_factory=list)
    warning: Optional[str] = None

    @property
    def label(self) -> str:
        return f"{self.repo!r}" + (f" change {self.change!r}" if self.change else "")


def _same_specs(root: Path, change: str) -> list[tuple[str, list[str]]]:
    """The other open changes with a delta for a spec this one has a delta for too: [(change, specs)]."""
    def specs(folder: Path) -> set[str]:
        return {str(p.parent.relative_to(folder / "specs")) for p in folder.glob("specs/**/spec.md")}

    changes = root / "openspec" / "changes"
    mine = specs(changes / change)
    if not mine:
        return []
    found = [(f.name, sorted(mine & specs(f))) for f in sorted(changes.iterdir()) if f.is_dir() and f.name not in ("archive", change)]
    return [(name, both) for name, both in found if both]


def queue_view(queue: Optional[_Queue]) -> Optional[dict[str, Any]]:
    if queue is None:
        return None
    counted = [i for i in queue.items if not i.get("excluded")]  # a change of the other kind is shown, but is no part of "N of M"
    started = sum(1 for i in counted if i["state"] not in ("waiting", "not_run"))
    return {"items": [dict(i) for i in queue.items], "action": queue.action, "position": started, "total": len(counted),
            "active": queue.active, "reason": queue.reason}


class ChatService:
    def __init__(self, repository, settings: Settings, roadmaps: RoadmapTool,
                 runner_factory: Optional[Callable[[], ChatRunner]] = None,
                 sign_in: Callable[[], Optional[str]] = sign_in_problem) -> None:
        self.repo, self.settings, self.roadmaps = repository, settings, roadmaps
        self._factory = runner_factory  # tests and the demo; otherwise the runner the settings name, made for each turn
        self.app_settings = AppSettings(settings)
        self._sign_in = sign_in
        self._repos: dict[str | tuple[str, str], _Live] = {}  # by repo, or (repo, change)
        self._queues: dict[str, _Queue] = {}
        self._split: dict[str, bool] = {}  # whether a repo's changes have their own worktrees, as last looked up
        self._known: dict[str, dict[str, Any]] = {}  # the store entry that was
        self._touched: dict[str, dict[str, set[str]]] = {}  # per repo and change: the files its worktree changed

    # --- which conversation, which folder

    async def _store(self, repo: str) -> dict[str, Any]:
        store = await asyncio.to_thread(self.roadmaps.store, repo)
        self._split[repo] = bool(store["path"]) and not store["missing"] and worktrees.applies(
            Path(store["path"]), Path(store["store"]), self.settings.worktree_dir)
        self._known[repo] = store
        return store

    def _tree(self, store: dict[str, Any], change: str) -> Path:
        return worktrees.folder(Path(store["path"]), self.settings.worktree_dir, change)

    def _slot(self, repo: str, store: dict[str, Any], change: Optional[str]) -> Optional[str]:
        """The change whose conversation a request is for; None for the repo's own. An archived change without a worktree has
        nothing of its own left to work in, so it is talked about in the repo's."""
        if not self._split.get(repo) or not worktrees.nameable(change):
            return None
        if change_state(Path(store["store"]), change) == "archived" and not worktrees.exists(self._tree(store, change)):
            live = self._repos.get((repo, change))
            return change if live and live.running else None
        return change

    def _folder(self, store: dict[str, Any], slot: Optional[str]) -> Path:
        return self._tree(store, slot) if slot else Path(store["path"]).resolve()

    def _of_repo(self, repo: str) -> list[_Live]:
        return [l for l in self._repos.values() if l.repo == repo]

    def _queued(self, repo: str, change: Optional[str]) -> Optional[_Queue]:
        """The running queue this conversation is part of: any of the repo's, or with worktrees one that holds the change."""
        queue = self._queues.get(repo)
        return queue if queue and queue.active and (not self._split.get(repo) or queue.holds(change)) else None

    # --- the log

    def _live(self, repo: str, change: Optional[str] = None) -> _Live:
        live = self._repos.setdefault((repo, change) if change else repo, _Live(repo=repo, change=change))
        if not live.loaded:
            try:
                live.session = self.repo.open_chat(self.settings.workspace_id, repo, change)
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

    def _config(self) -> Effective:
        """The settings for a turn about to start; read again each time, so a choice applies from the next turn."""
        try:
            return self.app_settings.current()
        except SettingsError as e:
            raise ChatError(str(e)) from None

    def _check_room(self, repo: str, folder: Optional[Path], limit: int, me: Optional[_Live] = None, queued: bool = False,
                    archiving: Optional[Path] = None) -> None:
        """Refuse when the limit is reached, another turn holds this code folder, or an Archive would write the same main specs
        as a running one. Runs with no await before the slot is taken, so two sends at once cannot both pass."""
        others = [(l.label, l.folder, bool(l.pending), l) for l in self._repos.values() if l is not me and l.running]
        for name, queue in self._queues.items():  # between its turns a queue keeps its place
            if queue.active and not (queued and name == repo) and not any(
                    l.running and (not self._split.get(name) or queue.holds(l.change)) for l in self._of_repo(name)):
                others.append((f"{name!r}", queue.folder, False, None))
        for label, f, _, live in others:
            if archiving and live and live.archiving == archiving:
                raise ChatBusy(f"{label} is being archived, and both would write the main specs. Wait for it to finish.")
            if folder and f and (f == folder or f.is_relative_to(folder) or folder.is_relative_to(f)):
                raise ChatBusy(f"The code folder is in use by {label}; wait for it or stop it first.")
        if len(others) >= limit:
            names = ", ".join(f"{label} (waiting for an answer)" if waits else label for label, _, waits, _ in sorted(others, key=lambda o: o[0]))
            raise ChatBusy(f"{len(others)} turns are already running, the limit is {limit}: {names}. "
                           "Wait for one to finish or stop it.")

    def _check_free(self, repo: str, live: _Live, queued: bool = False) -> None:
        """Refuse when this very conversation has a turn, or a queue will come to it."""
        what = f"change {live.change!r}" if live.change else "this repo"
        if live.running:
            raise ChatBusy(f"A turn is already running for {what}")
        if not queued and self._queued(repo, live.change):
            raise ChatBusy(f"{live.change!r} is in the queue of changes being applied. Wait for it or stop the queue."
                           if live.change else "A turn is already running for this repo")

    # --- where changes meet

    async def _warnings(self, repo: str, store: dict[str, Any], slot: Optional[str]) -> list[str]:
        """Where this change overlaps others. Nothing is ever stopped by it. Git is asked only once after a start; afterwards
        the files are looked up when a turn ends."""
        if not slot:
            return []
        if repo not in self._touched:
            found = await asyncio.to_thread(worktrees.all_touched, Path(store["path"]).resolve(), self.settings.worktree_dir)
            self._touched.setdefault(repo, found)
        out = [f"`{other}` also modifies the {'spec' if len(both) == 1 else 'specs'} {worktrees.names(both)}."
               for other, both in _same_specs(Path(store["store"]), slot)]
        files = self._touched[repo]
        for other in sorted(files):
            both = sorted(files[other] & files.get(slot, set())) if other != slot else []
            if both:
                out.append(f"`{other}` also changed {worktrees.names(both, 5)}.")
        return out

    def _others(self, repo: str, me: _Live) -> list[dict[str, Any]]:
        found = [{"change": l.change, "running": True, "waiting": bool(l.pending)} for l in self._of_repo(repo) if l is not me and l.running]
        return sorted(found, key=lambda o: o["change"] or "")

    # --- what a page asks

    async def view(self, repo: str, change: Optional[str] = None, after: int = -1) -> dict[str, Any]:
        store = await self._store(repo)
        slot = self._slot(repo, store, change)
        live, queue = self._live(repo, slot), self._queues.get(repo)
        warnings = await self._warnings(repo, store, slot)
        events = self._events(live, after) if live.session else []
        phase_now = self._phase(repo, live, store, change)
        tree = self._tree(store, slot) if slot else None
        return {
            "actions": actions.listed(repo, Path(store["store"]), change, phase_now, bool(live.session), live.sync_now),
            "repo": repo, "path": store["path"], "missing": store["missing"],
            "running": live.running or bool(self._queued(repo, slot)), "queue": queue_view(queue),
            "warning": live.warning, "change": change, "phase": phase_now, "accept_all": live.accept_all, "sync_now": live.sync_now,
            "session": str(live.session.id) if live.session else None,
            "last_seq": live.seq if live.session else -1,
            "pending": [p.item for p in live.pending.values()], "decisions": self._decisions_summary(Path(store["store"])),
            "branch": worktrees.branch(slot) if slot else None,
            "worktree": str(tree) if tree and worktrees.exists(tree) else None,
            "warnings": warnings, "others": self._others(repo, live) if self._split.get(repo) else [],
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
        store = await self._store(repo)
        sync_now = self._live(repo, self._slot(repo, store, change)).sync_now
        try:
            message = actions.prompt(action, repo, Path(store["store"]), change, name, sync_now)
        except ValueError as e:
            raise ChatError(str(e)) from None
        return await self.send(repo, message, change)

    async def send(self, repo: str, message: str, change: Optional[str] = None, _queued: bool = False) -> dict[str, Any]:
        message = message.strip()
        if not message:
            raise ChatError("Enter a message")
        store = await self._store(repo)
        if not store["path"] or store["missing"]:
            raise ChatError(f"No code folder is known for {repo!r}. Run `{self.roadmaps.name} register <folder>`.")
        slot, config = self._slot(repo, store, change), self._config()
        live, folder, root = self._live(repo, slot), self._folder(store, slot), Path(store["store"]).resolve()
        self._check_free(repo, live, _queued)
        archiving = root if message.split()[0] == ARCHIVE_COMMAND else None
        self._check_room(repo, folder, config.max_turns, live, _queued, archiving)
        live.running, live.folder, live.archiving, live.stop_asked = True, folder, archiving, False  # taken before anything is awaited
        try:
            runner = self._factory() if self._factory else make_runner(self.settings, config.runner)
            problem = await asyncio.to_thread(self._sign_in)
            if problem:
                raise ChatError(problem)
            if live.session is None:
                live.session = ChatSession(user_id=self.settings.user_id, workspace_id=self.settings.workspace_id, repo=repo,
                                           change_name=slot)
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
            code = Path(store["path"]).resolve()
            selected = f"the selected change is `{change}`" if change else "no change is selected"
            place = f"; you are in its worktree, branch `{worktrees.branch(slot)}`" if slot else ""
            request = TurnRequest(cwd=folder, prompt=f"{message}\n\n[Console: {selected}; phase {current}{place}]",
                                  session_id=live.session.agent_session_id, model=config.model, effort=config.effort,
                                  add_dirs=() if root.is_relative_to(folder) else (root,))
            live.runner, live.asking = runner, (root, change, current)
            live.task = asyncio.create_task(self._drive(repo, live, runner, request, change, current, code))
        except BaseException:
            live.running, live.archiving = False, None
            raise
        return {"started": True}

    async def apply_many(self, repo: str, changes: list[str], change: Optional[str] = None) -> dict[str, Any]:
        return await self.batch(repo, "apply", changes, change)

    async def archive_many(self, repo: str, changes: list[str], change: Optional[str] = None) -> dict[str, Any]:
        return await self.batch(repo, "archive", changes, change)

    async def batch(self, repo: str, action: str, changes: list[str], change: Optional[str] = None) -> dict[str, Any]:
        """Apply the ticked in-progress changes, or archive the ticked ready-to-archive ones, one after another, each in a new
        conversation. Apply goes after those a change must start after and skips a change whose prerequisite is not done; Archive
        only keeps that order. A ticked change of the other kind is shown as skipped. The first turn that does not finish ends the
        queue. Accept All stays on if the user turned it on in the conversation this is asked from, that of `change`."""
        if action not in BATCH_KINDS:
            raise ChatError(f"unknown action {action!r}")
        kind, word = BATCH_KINDS[action]
        names = list(dict.fromkeys(c.strip() for c in changes if c.strip()))
        if not names:
            raise ChatError("Tick at least one change")
        store = await self._store(repo)
        if not store["path"] or store["missing"]:
            raise ChatError(f"No code folder is known for {repo!r}. Run `{self.roadmaps.name} register <folder>`.")
        try:
            found = await asyncio.to_thread(self.roadmaps.read, repo)
        except RoadmapError as e:
            raise ChatError(str(e)) from None
        states = {c["change"]: c["state"] for c in (found["roadmap"] or {}).get("changes", [])}
        unknown = [n for n in names if n not in states]
        if not found["generated"] or unknown:
            raise ChatError(f"Not changes of this repo: {', '.join(unknown)}" if unknown else "The roadmap has not been read yet")
        matching = [n for n in names if states[n] == kind]
        if not matching:
            raise ChatError(f"None of the ticked changes is {word}: {', '.join(names)}")
        # checked after the awaits above, so nothing slips in
        split, root = self._split[repo], Path(store["store"])
        queue = self._queues.get(repo)
        if queue and queue.active:
            raise ChatBusy("Changes of this repo are already being applied or archived")
        slots = {n: self._slot(repo, store, n) for n in matching}
        for slot in dict.fromkeys(slots.values()):
            self._check_free(repo, self._live(repo, slot))
        folder = None if split else Path(store["path"]).resolve()
        self._check_room(repo, folder, self._config().max_turns, archiving=root.resolve() if action == "archive" else None)
        matching = ordered(matching, {n: prerequisites(root, n) for n in matching})
        items: list[dict[str, Any]] = [{"change": n, "state": "waiting"} for n in matching]
        items += [{"change": n, "state": "skipped", "excluded": True,
                   "reason": f"{BATCH_WORDS.get(states[n], states[n])}, not {word}"} for n in names if states[n] != kind]
        self._queues[repo] = queue = _Queue(items, action=action, folder=folder,
                                            accept_all=self._live(repo, self._slot(repo, store, change)).accept_all,
                                            sync_now=self._live(repo, self._slot(repo, store, change)).sync_now)
        queue.task = asyncio.create_task(self._run_queue(repo, queue, store))
        return {"started": True, "queue": queue_view(queue)}

    async def _run_queue(self, repo: str, queue: _Queue, store: dict[str, Any]) -> None:
        root, code = Path(store["store"]), Path(store["path"]).resolve()
        unmerged = {"unmerged": lambda name: worktrees.unmerged(code, name)} if self._split[repo] else {}
        try:
            for item in queue.items:
                if item["state"] != "waiting":  # ticked, but of the other kind
                    continue
                if queue.cancelled:
                    queue.reason = queue.reason or "stopped by the user"
                    break
                # looked up now, not at the start: an earlier turn of this queue may have finished the prerequisite
                why = None
                try:
                    if queue.action == "apply":  # an archive only keeps the order; it does not need the code of what it follows
                        why = await asyncio.to_thread(blocked, root, item["change"], [i["change"] for i in queue.items], **unmerged)
                except WorktreeError as e:
                    why = f"what it must start after could not be checked: {e}"
                if queue.cancelled:  # while that was looked up
                    queue.reason = queue.reason or "stopped by the user"
                    break
                if why:
                    item["state"], item["reason"] = "skipped", why
                    continue
                item["state"] = "running"
                live = self._live(repo, self._slot(repo, store, item["change"]))
                try:
                    message = actions.prompt(queue.action, repo, root, item["change"], sync_now=queue.sync_now)
                    self._close(repo, live, queued=True)
                    if live.change:
                        live.accept_all, live.sync_now = queue.accept_all, queue.sync_now
                    await self.send(repo, message, item["change"], _queued=True)
                except ChatError as e:
                    item["state"], queue.reason = "failed", str(e)
                    break
                status = await live.task
                queue.accept_all, queue.sync_now = live.accept_all, live.sync_now  # the user may have changed them meanwhile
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
                     change: Optional[str], sent_phase: str, code: Path) -> str:
        """Runs the turn, in a worktree made first if the change has none; returns how it ended: done | stopped | error."""
        started = time.monotonic()
        result: dict[str, Any] = {}
        try:
            if live.change:
                for note in await asyncio.to_thread(worktrees.ensure, code, live.folder, live.change):
                    self._record(repo, live, "warning", {"reason": note})
                if live.stop_asked:  # nothing was running that could have been stopped
                    result = {"status": "stopped"}
                    return "stopped"
            async for event in runner.run_turn(request, lambda tool, inp: self._ask(repo, live, tool, inp)):
                if event.kind is EventKind.FINISHED:
                    result = event.data
                else:
                    data = event.data
                    if event.kind is EventKind.ERROR and (request.model or request.effort):
                        data = {**data, "reason": f"{data.get('reason')} (model and effort set on the Settings page: "
                                                  f"{request.model or 'default'}, {request.effort or 'default'})"}
                    self._record(repo, live, event.kind.value, data)
        except WorktreeError as e:  # the agent must not work anywhere else instead
            self._record(repo, live, EventKind.ERROR.value, {"reason": f"The folder for this change could not be made, so nothing was started: {e}"})
        except Exception as e:
            log.exception("the agent turn failed")
            self._record(repo, live, EventKind.ERROR.value, {"reason": f"{type(e).__name__}: {e}"})
        finally:
            try:
                self._finish(repo, live, runner, result, change, sent_phase, int((time.monotonic() - started) * 1000))
                if live.change:
                    await self._look_at(repo, live.change, code, live.folder)
                await asyncio.to_thread(self.roadmaps.refresh, repo)  # so the page shows what the turn changed
            except RoadmapError as e:
                self._record(repo, live, "warning", {"reason": f"The documents view could not be refreshed: {e}"})
            except Exception:
                log.exception("cannot close the turn")
            finally:
                live.running, live.runner, live.archiving = False, None, None
        return result.get("status", "error")

    async def _look_at(self, repo: str, change: str, code: Path, path: Path) -> None:
        """Note which files the change's worktree has changed by now."""
        if repo not in self._touched or not worktrees.exists(path):
            return  # looked up for all of them on the next view
        try:
            self._touched[repo][change] = await asyncio.to_thread(worktrees.touched, code, path)
        except WorktreeError:
            log.exception("cannot see what the change touched")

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

    def _asked(self, repo: str, ask_id: str) -> Optional[_Live]:
        """The conversation a request is waiting in; its id is enough to find it."""
        return next((l for l in self._of_repo(repo) if ask_id in l.pending), None)

    def answer(self, repo: str, ask_id: str, decision: Optional[str] = None,
               answers: Optional[dict[str, str]] = None) -> dict[str, Any]:
        live = self._asked(repo, ask_id)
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
        if self._asked(repo, decision_id):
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
        store = await self._store(repo)
        found = await self._document(repo, change, document)
        if decisions.fingerprint(found["text"]) != mark:
            raise ChatError(f"The {document} changed since this page showed it. Read it again before approving.")
        root = Path(store["store"])
        live = self._live(repo, self._slot(repo, store, change))
        decisions.approve(root, change, document, self._phase(repo, live, store, change), mark, self.settings.user_id)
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
        found["decisions_error"] = found["worktree"] = None
        if kind == "change":
            store = await self._store(repo)
            root = Path(store["store"])
            if self._split[repo] and worktrees.nameable(name) and worktrees.exists(self._tree(store, name)):
                found["worktree"] = str(self._tree(store, name))
            for d in found["documents"]:
                if d["text"] is None or not decisions.approvable(d["label"]):
                    continue
                d["fingerprint"], d["approval"] = decisions.fingerprint(d["text"]), None
                try:
                    d["approval"] = decisions.approval(root, name, d["label"], d["fingerprint"])
                except DecisionError as e:
                    found["decisions_error"] = str(e)
        return found

    async def accept_all(self, repo: str, on: bool, change: Optional[str] = None) -> dict[str, Any]:
        """Allow the permission requests of this conversation without asking. Questions, and calls that look
        destructive, still wait for the user."""
        store = await self._store(repo)
        live = self._live(repo, self._slot(repo, store, change))
        live.accept_all = on
        if on:  # what is waiting now is accepted too
            for ask_id, pending in list(live.pending.items()):
                if pending.item["kind"] == "permission" and not pending.item["destructive"] and not pending.future.done():
                    self._record(repo, live, "permission_answer",
                                 {"tool": pending.item["tool"], "input": pending.item["input"], "decision": "auto"})
                    pending.future.set_result("auto")
                    live.pending.pop(ask_id, None)
        return {"accept_all": on}

    async def sync_now(self, repo: str, on: bool, change: Optional[str] = None) -> dict[str, Any]:
        """Answer the sync question of an Archive in this conversation (and the rest of a queue) with "sync now", unasked.
        Permission requests and every other question still wait."""
        store = await self._store(repo)
        self._live(repo, self._slot(repo, store, change)).sync_now = on
        return {"sync_now": on}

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

    async def stop(self, repo: str, change: Optional[str] = None) -> dict[str, Any]:
        """Stop the turn of one conversation, and the queue it is part of. Asks the store command nothing, so that it works
        whatever else does not."""
        if repo not in self._known:  # nothing was ever started or shown
            return {"stopping": False}
        slot = self._slot(repo, self._known[repo], change)
        live, queue = self._repos.get((repo, slot) if slot else repo), self._queued(repo, slot)
        if queue:
            queue.cancelled = True  # the rest of the queue does not start
            live = next((l for l in self._of_repo(repo) if l.running and (not l.change or queue.holds(l.change))), live)
        return {"stopping": await self._stop(live) or bool(queue)}

    async def _stop(self, live: Optional[_Live]) -> bool:
        if not live or not live.running or live.runner is None:
            return False
        live.stop_asked, runner = True, live.runner
        stopping = asyncio.create_task(runner.cancel())  # marks it stopped before the waiting requests are released
        await asyncio.sleep(0)
        self._release(live.repo, live, "the turn was stopped")
        await stopping
        return True

    async def new_conversation(self, repo: str, change: Optional[str] = None) -> dict[str, Any]:
        store = await self._store(repo)
        self._close(repo, self._live(repo, self._slot(repo, store, change)))
        return {"new": True}

    def _close(self, repo: str, live: _Live, queued: bool = False) -> None:
        if live.running or (not queued and self._queued(repo, live.change)):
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
        if not queued:  # a queue goes through several conversations on the user's one yes
            live.accept_all = live.sync_now = False

    # --- removing a worktree

    async def _removable(self, repo: str, change: str) -> tuple[Path, Path, _Live]:
        """(clone, worktree, conversation) of an archived change; refuses any other, and one with a turn."""
        store = await self._store(repo)
        if not self._split[repo] or not worktrees.nameable(change):
            raise ChatError(f"{change} has no worktree of its own")
        if change_state(Path(store["store"]), change) != "archived":
            raise ChatError(f"{change} is not archived yet")
        live = self._live(repo, change)
        self._check_free(repo, live)
        return Path(store["path"]).resolve(), self._tree(store, change), live

    async def worktree_check(self, repo: str, change: str) -> dict[str, Any]:
        """Whether the worktree may be removed, and what would go with it. Asks GitHub."""
        code, path, _ = await self._removable(repo, change)
        try:
            found = await asyncio.to_thread(worktrees.removal, code, path, change)
        except WorktreeError as e:
            raise ChatError(str(e)) from None
        return {"allowed": found.allowed, "reason": found.reason, "lost": list(found.lost), "by_hand": list(found.by_hand), "path": str(path)}

    async def worktree_remove(self, repo: str, change: str, seen: list[str]) -> dict[str, Any]:
        """Remove it; `seen` are the files the user was told would be lost."""
        code, path, live = await self._removable(repo, change)
        live.running, live.folder = True, path  # no turn may start in it meanwhile
        try:
            await asyncio.to_thread(worktrees.remove, code, path, change, seen)
        except WorktreeError as e:
            raise ChatError(str(e)) from None
        finally:
            live.running = False
        self._touched.get(repo, {}).pop(change, None)
        self._close(repo, live)  # the agent's session belonged to that folder; the log keeps the conversation
        return {"removed": True}

    async def shutdown(self) -> None:
        for queue in self._queues.values():
            queue.cancelled = True
        for live in list(self._repos.values()):
            if live.running:
                await self._stop(live)
                if live.task:
                    await asyncio.wait([live.task], timeout=10)
        for queue in self._queues.values():
            if queue.task:
                await asyncio.wait([queue.task], timeout=10)
