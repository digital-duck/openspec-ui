"""The checkpoint engine: drives one OpenSpec change through gated stages.

Git and `openspec/` are canonical (design D1). The database holds the run's transient
state and an index; the pending gate is always derivable from OpenSpec status plus
recorded decisions (see flow.next_action).
"""

from __future__ import annotations

import asyncio
import uuid
from pathlib import Path
from typing import Callable, Optional

from .audit import AuditWriter
from .config import Settings
from .db.models import Decision, Event, Run, TestEvidence, utcnow
from .db.repository import Repository
from .flow import (
    STAGE_BY_NAME,
    STAGES,
    ActionKind,
    DecisionFact,
    DecisionType,
    Gate,
    Stage,
    blocking_gate,
    next_action,
)
from .openspec_cli import change_exists, change_status, new_change
from .prompts import stage_prompt
from .runner.base import AgentRunner
from .runner.events import EventKind
from .runner.worktree import commit_all, create_worktree, head_sha
from .test_runner import run_tests

# Run states
IDLE, RUNNING, WAITING_GATE, WAITING_ANSWER = "idle", "running", "waiting_gate", "waiting_answer"
FAILED, CANCELLED, DONE = "failed", "cancelled", "done"

_GATE_STAGE = {s.gate.value: s.name for s in STAGES}

DecisionWriter = Callable[[Run, Decision], Decision]


class GateError(Exception):
    """A request violated the checkpoint rules (wrong gate, missing comment, busy run...)."""


class Engine:
    def __init__(
        self,
        repo: Repository,
        settings: Settings,
        runner_factory: Callable[[], AgentRunner],
        *,
        openspec_binary: str = "openspec",
        test_fn: Callable = run_tests,
        decision_writer: Optional[DecisionWriter] = None,
    ) -> None:
        self.repo = repo
        self.settings = settings
        self._runner_factory = runner_factory
        self._openspec = openspec_binary
        self._test_fn = test_fn
        self._decision_writer = decision_writer if decision_writer is not None else AuditWriter(repo)
        self._active: dict[uuid.UUID, AgentRunner] = {}

    # ---- lifecycle -------------------------------------------------------

    def create_run(self, change_name: str, intent: Optional[str] = None) -> Run:
        wt = create_worktree(self.settings.target_repo, change_name, self.settings.worktree_dir)
        if not change_exists(wt.path, change_name, self._openspec):
            new_change(wt.path, change_name, self._openspec)
        run = Run(
            user_id=self.settings.user_id,
            workspace_id=self.settings.workspace_id,
            change_name=change_name,
            intent=intent,
            target_repo=str(wt.repo),
            branch=wt.branch,
            worktree_path=str(wt.path),
            state=IDLE,
        )
        return self.repo.add_run(run)

    def recover(self) -> list[Run]:
        """Call at startup. A run left 'running' lost its process: mark it failed.

        Waiting states are untouched; they are restored from recorded state.
        """
        fixed = []
        for run in self.repo.list_runs(self.settings.workspace_id):
            if run.state == RUNNING:
                run.state = FAILED
                self._record(run, None, EventKind.ERROR.value, {"reason": "interrupted by engine restart"})
                fixed.append(self.repo.save_run(run))
        return fixed

    def get_run(self, run_id: uuid.UUID) -> Run:
        run = self.repo.get_run(run_id)
        if run is None:
            raise GateError(f"unknown run {run_id}")
        return run

    # ---- gate rules ------------------------------------------------------

    def start_stage(self, run_id: uuid.UUID, stage_name: str) -> Stage:
        """Check that `stage_name` may start; raise GateError if an earlier gate is open."""
        run = self.get_run(run_id)
        stage = STAGE_BY_NAME.get(stage_name)
        if stage is None:
            raise GateError(f"unknown stage {stage_name!r}")
        blocker = blocking_gate(stage, self._facts(run))
        if blocker is not None:
            raise GateError(f"stage {stage_name!r} cannot start: gate {blocker.value!r} is not approved")
        return stage

    def submit_decision(
        self, run_id: uuid.UUID, gate: str, type: str, comment: Optional[str] = None, user_id: Optional[str] = None
    ) -> Decision:
        run = self.get_run(run_id)
        if run.state != WAITING_GATE or run.pending_gate != gate:
            raise GateError(f"run is not waiting at gate {gate!r} (state={run.state}, pending={run.pending_gate})")
        if type not in (DecisionType.APPROVE.value, DecisionType.REQUEST_CHANGES.value):
            raise GateError(f"decision type {type!r} is not valid at a gate")
        comment = (comment or "").strip() or None
        if type == DecisionType.REQUEST_CHANGES.value and comment is None:
            raise GateError("request_changes requires a comment")

        evidence_id = None
        if gate == Gate.AFTER_TESTS.value:
            evidence = self.repo.list_test_evidence(run.id)
            evidence_id = evidence[-1].id if evidence else None

        decision = Decision(
            run_id=run.id,
            user_id=user_id or self.settings.user_id,
            workspace_id=run.workspace_id,
            gate=gate,
            type=type,
            comment=comment,
            evidence_id=evidence_id,
        )
        decision = self._decision_writer(run, decision)
        decision = self.repo.add_decision(decision)
        run.state, run.pending_gate = IDLE, None
        self.repo.save_run(run)
        return decision

    def answer_question(self, run_id: uuid.UUID, answer: str, user_id: Optional[str] = None) -> Decision:
        run = self.get_run(run_id)
        if run.state != WAITING_ANSWER or not run.pending_question:
            raise GateError("run is not waiting for an answer")
        if not (answer or "").strip():
            raise GateError("answer must not be empty")
        q = dict(run.pending_question)
        stage = STAGE_BY_NAME[q["stage"]]
        decision = Decision(
            run_id=run.id,
            user_id=user_id or self.settings.user_id,
            workspace_id=run.workspace_id,
            gate=stage.gate.value,
            type=DecisionType.ANSWER.value,
            comment=answer.strip(),
        )
        decision = self._decision_writer(run, decision)
        decision = self.repo.add_decision(decision)
        q["answer"] = answer.strip()
        run.pending_question, run.state = q, IDLE
        self.repo.save_run(run)
        return decision

    async def cancel(self, run_id: uuid.UUID) -> None:
        runner = self._active.get(run_id)
        if runner is None:
            raise GateError("run is not running")
        await runner.cancel()

    # ---- driving ---------------------------------------------------------

    async def advance(self, run_id: uuid.UUID) -> Run:
        """Run agent work until the next human checkpoint (or failure / completion)."""
        run = self.get_run(run_id)
        if run.state not in (IDLE, FAILED):
            raise GateError(f"run cannot advance from state {run.state!r}")
        run.state, run.pending_gate = RUNNING, None
        run = self.repo.save_run(run)
        try:
            while True:
                action = next_action(self._status(run), self._facts(run), self._apply_finished(run))
                if action.kind is ActionKind.DONE:
                    run.state = DONE
                    break
                if action.kind is ActionKind.AWAIT_GATE:
                    run.state, run.pending_gate = WAITING_GATE, action.stage.gate.value
                    break
                outcome = await self._run_stage(run, action.stage, action.feedback)
                run = self.get_run(run_id)  # _run_stage may have updated the run
                if outcome == "question":
                    run.state = WAITING_ANSWER
                    break
                if outcome in ("error", "cancelled"):
                    run.state = FAILED if outcome == "error" else CANCELLED
                    break
        except Exception as e:  # keep the run inspectable instead of stuck in 'running'
            run = self.get_run(run_id)
            self._record(run, None, EventKind.ERROR.value, {"reason": f"engine error: {e}"})
            run.state = FAILED
            self.repo.save_run(run)
            raise
        return self.repo.save_run(run)

    async def _run_stage(self, run: Run, stage: Stage, feedback: Optional[str]) -> str:
        workdir = Path(run.worktree_path)
        q = run.pending_question or {}
        if "answer" in q:  # resume the paused session with the human's answer
            prompt, session_id = q["answer"], run.session_id
        else:
            prompt, session_id = stage_prompt(stage.name, run.change_name, run.intent, feedback), None
        run.pending_question = None
        self.repo.save_run(run)

        runner = self._runner_factory()
        self._active[run.id] = runner
        outcome, finished = "error", {}
        try:
            async for ev in runner.run_turn(workdir, prompt, session_id=session_id):
                self._record(run, stage.name, ev.kind.value, ev.data)
                if ev.kind is EventKind.QUESTION:
                    run.pending_question = {"stage": stage.name, **ev.data}
                if ev.kind is EventKind.FINISHED:
                    finished = ev.data
        finally:
            self._active.pop(run.id, None)

        status = finished.get("status")
        run.session_id = finished.get("session_id") or run.session_id
        if status == "needs_answer" and run.pending_question:
            outcome = "question"
        elif status == "cancelled":
            outcome = "cancelled"
        elif status == "done":
            outcome = await self._after_turn(run, stage)
        self.repo.save_run(run)
        return outcome

    async def _after_turn(self, run: Run, stage: Stage) -> str:
        workdir = Path(run.worktree_path)
        if stage.name == "apply":
            result = await asyncio.to_thread(self._test_fn, self.settings.test_command, workdir)
            self.repo.add_test_evidence(
                TestEvidence(
                    run_id=run.id, user_id=run.user_id, workspace_id=run.workspace_id,
                    command=result.command, exit_code=result.exit_code, output=result.output,
                )
            )
            self._record(run, stage.name, "test_output", {"command": result.command, "exit_code": result.exit_code})
        else:
            missing = [a for a in stage.artifacts if a not in self._status(run).done()]
            if missing:
                self._record(run, stage.name, EventKind.ERROR.value,
                             {"reason": f"agent finished but artifacts are missing: {missing}"})
                return "error"
        message = f"openspec-ui: {run.change_name}: {stage.name} output"
        sha = await asyncio.to_thread(commit_all, workdir, message)
        self._record(run, stage.name, "commit", {"sha": sha, "message": message})
        return "done"

    # ---- derived facts ---------------------------------------------------

    def _status(self, run: Run):
        return change_status(Path(run.worktree_path), run.change_name, self._openspec)

    def _apply_finished(self, run: Run) -> bool:
        return bool(self.repo.list_test_evidence(run.id))

    def _facts(self, run: Run) -> list[DecisionFact]:
        events = self.repo.list_events(run.id)
        evidence = self.repo.list_test_evidence(run.id)
        facts = []
        for d in self.repo.list_decisions(run.id):
            revised = False
            if d.type == DecisionType.REQUEST_CHANGES.value:
                stage = _GATE_STAGE[d.gate]
                if stage == "apply":
                    revised = any(e.created_at > d.created_at for e in evidence)
                else:
                    revised = any(
                        e.stage == stage and e.kind == EventKind.FINISHED.value
                        and e.payload.get("status") == "done" and e.created_at > d.created_at
                        for e in events
                    )
            facts.append(DecisionFact(d.gate, d.type, d.comment, revised))
        return facts

    def _record(self, run: Run, stage: Optional[str], kind: str, payload: dict) -> Event:
        try:
            sha = head_sha(Path(run.worktree_path)) if run.worktree_path else None
        except Exception:
            sha = None
        return self.repo.add_event(
            Event(
                run_id=run.id, user_id=run.user_id, workspace_id=run.workspace_id,
                seq=self.repo.next_event_seq(run.id), stage=stage, kind=kind,
                payload=payload, commit_sha=sha, created_at=utcnow(),
            )
        )
