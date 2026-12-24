"""Portable table models.

Rules (see design.md D7): UUID primary keys, UTC timestamps, JSON columns for
payloads, user_id/workspace_id on every record. No engine-specific types.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any, Optional

from sqlalchemy import JSON, Column, DateTime, Text, TypeDecorator, Uuid
from sqlmodel import Field, SQLModel


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class UTCDateTime(TypeDecorator):
    """Store and return timezone-aware UTC datetimes on any engine.

    Some engines (SQLite) drop tzinfo; normalize on the way in and out.
    """

    impl = DateTime(timezone=True)
    cache_ok = True

    def process_bind_param(self, value: Optional[datetime], dialect):
        if value is None:
            return None
        if value.tzinfo is None:
            raise ValueError("naive datetime not allowed; use UTC-aware values")
        return value.astimezone(timezone.utc)

    def process_result_value(self, value: Optional[datetime], dialect):
        if value is None:
            return None
        if value.tzinfo is None:
            return value.replace(tzinfo=timezone.utc)
        return value.astimezone(timezone.utc)


def _uuid_pk() -> Any:
    return Field(default_factory=uuid.uuid4, sa_column=Column(Uuid, primary_key=True))


def _uuid_fk(table: str, nullable: bool = False) -> Any:
    from sqlalchemy import ForeignKey

    return Field(sa_column=Column(Uuid, ForeignKey(f"{table}.id"), nullable=nullable, index=True))


def _ts() -> Any:
    return Field(default_factory=utcnow, sa_column=Column(UTCDateTime, nullable=False))


class Run(SQLModel, table=True):
    __tablename__ = "run"

    id: uuid.UUID = _uuid_pk()
    user_id: str = Field(index=True)
    workspace_id: str = Field(index=True)
    change_name: str = Field(index=True)
    intent: Optional[str] = Field(default=None, sa_column=Column(Text))
    target_repo: str
    branch: Optional[str] = None
    worktree_path: Optional[str] = None
    state: str = Field(default="idle", index=True)
    pending_gate: Optional[str] = None
    session_id: Optional[str] = None
    pending_question: Optional[dict] = Field(default=None, sa_column=Column(JSON))
    created_at: datetime = _ts()
    updated_at: datetime = _ts()


class TestEvidence(SQLModel, table=True):
    __tablename__ = "test_evidence"
    __test__ = False  # not a pytest class

    id: uuid.UUID = _uuid_pk()
    run_id: uuid.UUID = _uuid_fk("run")
    user_id: str
    workspace_id: str
    command: str
    exit_code: int
    output: str = Field(sa_column=Column(Text, nullable=False))
    created_at: datetime = _ts()


class Decision(SQLModel, table=True):
    __tablename__ = "decision"

    id: uuid.UUID = _uuid_pk()
    run_id: uuid.UUID = _uuid_fk("run")
    user_id: str
    workspace_id: str
    gate: str = Field(index=True)
    type: str  # approve | request_changes | answer
    comment: Optional[str] = Field(default=None, sa_column=Column(Text))
    file_path: Optional[str] = None  # committed decision file (canonical record)
    commit_sha: Optional[str] = None
    evidence_id: Optional[uuid.UUID] = _uuid_fk("test_evidence", nullable=True)
    created_at: datetime = _ts()


class Event(SQLModel, table=True):
    __tablename__ = "event"

    id: uuid.UUID = _uuid_pk()
    run_id: uuid.UUID = _uuid_fk("run")
    user_id: str
    workspace_id: str
    seq: int  # order within the run
    stage: Optional[str] = None
    kind: str  # message | tool_call | file_edit | question | error | finished | test_output
    payload: dict = Field(default_factory=dict, sa_column=Column(JSON, nullable=False))
    commit_sha: Optional[str] = None
    created_at: datetime = _ts()


class ChatSession(SQLModel, table=True):
    """One conversation with the agent about one repo, or about one change of a repo whose changes have their own worktrees."""

    __tablename__ = "chat_session"

    id: uuid.UUID = _uuid_pk()
    user_id: str
    workspace_id: str = Field(index=True)
    repo: str = Field(index=True)
    change_name: Optional[str] = None  # the change it belongs to; None: the repo's own conversation
    agent_session_id: Optional[str] = None
    closed: bool = False
    created_at: datetime = _ts()
    updated_at: datetime = _ts()


class ChatEvent(SQLModel, table=True):
    __tablename__ = "chat_event"

    id: uuid.UUID = _uuid_pk()
    session_id: uuid.UUID = _uuid_fk("chat_session")
    user_id: str
    workspace_id: str
    repo: str
    seq: int  # order within the session
    kind: str
    payload: dict = Field(default_factory=dict, sa_column=Column(JSON, nullable=False))
    created_at: datetime = _ts()


class ChatTurn(SQLModel, table=True):
    """What one turn cost, for later reports. Token counts are empty when the runner reports none."""

    __tablename__ = "chat_turn"

    id: uuid.UUID = _uuid_pk()
    session_id: uuid.UUID = _uuid_fk("chat_session")
    user_id: str
    workspace_id: str
    repo: str = Field(index=True)
    change_name: Optional[str] = None
    phase: str
    runner: str
    status: str
    duration_ms: int
    input_tokens: Optional[int] = None
    output_tokens: Optional[int] = None
    cache_read_tokens: Optional[int] = None
    cache_write_tokens: Optional[int] = None
    created_at: datetime = _ts()
