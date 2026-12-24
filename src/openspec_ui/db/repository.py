"""Repository interface and its SQL implementation.

Engine code depends on `Repository`, never on SQLModel sessions directly.
"""

from __future__ import annotations

import uuid
from typing import Optional, Protocol, Sequence

from sqlalchemy import func
from sqlmodel import Session, select

from .models import ChatEvent, ChatSession, ChatTurn, Decision, Event, Run, TestEvidence, utcnow


class Repository(Protocol):
    def add_run(self, run: Run) -> Run: ...
    def get_run(self, run_id: uuid.UUID) -> Optional[Run]: ...
    def save_run(self, run: Run) -> Run: ...
    def list_runs(self, workspace_id: str) -> Sequence[Run]: ...
    def add_decision(self, decision: Decision) -> Decision: ...
    def list_decisions(self, run_id: uuid.UUID) -> Sequence[Decision]: ...
    def update_decision(self, decision: Decision) -> Decision: ...
    def add_event(self, event: Event) -> Event: ...
    def list_events(self, run_id: uuid.UUID, after_seq: int = -1) -> Sequence[Event]: ...
    def next_event_seq(self, run_id: uuid.UUID) -> int: ...
    def add_test_evidence(self, evidence: TestEvidence) -> TestEvidence: ...
    def get_test_evidence(self, evidence_id: uuid.UUID) -> Optional[TestEvidence]: ...
    def list_test_evidence(self, run_id: uuid.UUID) -> Sequence[TestEvidence]: ...


class SqlRepository:
    """Repository over a SQLModel/SQLAlchemy engine. Uses no engine-specific SQL."""

    def __init__(self, engine) -> None:
        self._engine = engine

    def _add(self, obj):
        with Session(self._engine) as s:
            s.add(obj)
            s.commit()
            s.refresh(obj)
            s.expunge(obj)
        return obj

    def add_run(self, run: Run) -> Run:
        return self._add(run)

    def get_run(self, run_id: uuid.UUID) -> Optional[Run]:
        with Session(self._engine) as s:
            return s.get(Run, run_id)

    def save_run(self, run: Run) -> Run:
        run.updated_at = utcnow()
        with Session(self._engine) as s:
            merged = s.merge(run)
            s.commit()
            s.refresh(merged)
            s.expunge(merged)
        return merged

    def list_runs(self, workspace_id: str) -> Sequence[Run]:
        with Session(self._engine) as s:
            stmt = select(Run).where(Run.workspace_id == workspace_id).order_by(Run.created_at)
            return list(s.exec(stmt))

    def add_decision(self, decision: Decision) -> Decision:
        return self._add(decision)

    def list_decisions(self, run_id: uuid.UUID) -> Sequence[Decision]:
        with Session(self._engine) as s:
            stmt = select(Decision).where(Decision.run_id == run_id).order_by(Decision.created_at)
            return list(s.exec(stmt))

    def update_decision(self, decision: Decision) -> Decision:
        with Session(self._engine) as s:
            merged = s.merge(decision)
            s.commit()
            s.refresh(merged)
            s.expunge(merged)
        return merged

    def add_event(self, event: Event) -> Event:
        return self._add(event)

    def list_events(self, run_id: uuid.UUID, after_seq: int = -1) -> Sequence[Event]:
        with Session(self._engine) as s:
            stmt = (
                select(Event)
                .where(Event.run_id == run_id, Event.seq > after_seq)
                .order_by(Event.seq)
            )
            return list(s.exec(stmt))

    def next_event_seq(self, run_id: uuid.UUID) -> int:
        with Session(self._engine) as s:
            stmt = select(func.max(Event.seq)).where(Event.run_id == run_id)
            top = s.exec(stmt).one()
            return 0 if top is None else top + 1

    def add_test_evidence(self, evidence: TestEvidence) -> TestEvidence:
        return self._add(evidence)

    def get_test_evidence(self, evidence_id: uuid.UUID) -> Optional[TestEvidence]:
        with Session(self._engine) as s:
            return s.get(TestEvidence, evidence_id)

    def list_test_evidence(self, run_id: uuid.UUID) -> Sequence[TestEvidence]:
        with Session(self._engine) as s:
            stmt = select(TestEvidence).where(TestEvidence.run_id == run_id).order_by(TestEvidence.created_at)
            return list(s.exec(stmt))

    # --- the Console's passive log
    def open_chat(self, workspace_id: str, repo: str, change: Optional[str] = None) -> Optional[ChatSession]:
        """The open conversation of a change, or with None the repo's own."""
        with Session(self._engine) as s:
            stmt = (select(ChatSession)
                    .where(ChatSession.workspace_id == workspace_id, ChatSession.repo == repo, ChatSession.change_name == change,
                           ChatSession.closed == False)  # noqa: E712
                    .order_by(ChatSession.created_at.desc()))
            return s.exec(stmt).first()

    def add_chat(self, session: ChatSession) -> ChatSession:
        return self._add(session)

    def save_chat(self, session: ChatSession) -> None:
        session.updated_at = utcnow()
        with Session(self._engine) as s:
            s.merge(session)
            s.commit()

    def add_chat_event(self, event: ChatEvent) -> None:
        with Session(self._engine) as s:
            s.add(event)
            s.commit()
            s.refresh(event)
            s.expunge(event)

    def chat_events(self, session_id: uuid.UUID, after_seq: int = -1) -> Sequence[ChatEvent]:
        with Session(self._engine) as s:
            stmt = select(ChatEvent).where(ChatEvent.session_id == session_id, ChatEvent.seq > after_seq).order_by(ChatEvent.seq)
            return list(s.exec(stmt))

    def last_chat_seq(self, session_id: uuid.UUID) -> int:
        with Session(self._engine) as s:
            top = s.exec(select(func.max(ChatEvent.seq)).where(ChatEvent.session_id == session_id)).one()
            return -1 if top is None else top

    def repo_chat_messages(self, workspace_id: str, repo: str) -> list[dict]:
        """What the user sent about a repo, in every conversation."""
        with Session(self._engine) as s:
            stmt = (select(ChatEvent)
                    .where(ChatEvent.workspace_id == workspace_id, ChatEvent.repo == repo, ChatEvent.kind == "user")
                    .order_by(ChatEvent.created_at))
            return [e.payload for e in s.exec(stmt)]

    def add_chat_turn(self, turn: ChatTurn) -> None:
        with Session(self._engine) as s:
            s.add(turn)
            s.commit()

    def chat_turns(self, workspace_id: str, repo: str) -> Sequence[ChatTurn]:
        with Session(self._engine) as s:
            stmt = select(ChatTurn).where(ChatTurn.workspace_id == workspace_id, ChatTurn.repo == repo).order_by(ChatTurn.created_at)
            return list(s.exec(stmt))

    # --- reads for the Chat Log (never write)
    def chat_sessions(self, workspace_id: str) -> Sequence[ChatSession]:
        with Session(self._engine) as s:
            stmt = select(ChatSession).where(ChatSession.workspace_id == workspace_id).order_by(ChatSession.created_at)
            return list(s.exec(stmt))

    def chat_session(self, workspace_id: str, session_id: uuid.UUID) -> Optional[ChatSession]:
        with Session(self._engine) as s:
            found = s.get(ChatSession, session_id)
            return found if found is not None and found.workspace_id == workspace_id else None

    def workspace_chat_events(self, workspace_id: str) -> Sequence[ChatEvent]:
        """Every recorded event of the workspace, in conversation order."""
        with Session(self._engine) as s:
            stmt = select(ChatEvent).where(ChatEvent.workspace_id == workspace_id).order_by(ChatEvent.session_id, ChatEvent.seq)
            return list(s.exec(stmt))
