import uuid
from datetime import datetime, timezone

import pytest

from openspec_ui.db.models import Decision, Event, Run, TestEvidence, UTCDateTime


def run_kwargs():
    return dict(user_id="local", workspace_id="default")


def test_run_defaults():
    r = Run(change_name="c", target_repo="/r", **run_kwargs())
    assert isinstance(r.id, uuid.UUID)
    assert r.created_at.tzinfo is not None
    assert r.created_at.utcoffset().total_seconds() == 0
    assert r.state == "idle"


@pytest.mark.parametrize("cls", [Run, Decision, Event, TestEvidence])
def test_every_table_has_ownership_columns(cls):
    cols = set(cls.__table__.columns.keys())
    assert {"id", "user_id", "workspace_id", "created_at"} <= cols


def test_event_payload_is_json_and_decision_has_gate():
    e = Event(run_id=uuid.uuid4(), seq=0, kind="message", payload={"text": "hi"}, **run_kwargs())
    assert e.payload == {"text": "hi"}
    d = Decision(run_id=uuid.uuid4(), gate="proposal", type="approve", **run_kwargs())
    assert d.comment is None


def test_naive_datetime_rejected():
    with pytest.raises(ValueError):
        UTCDateTime().process_bind_param(datetime(2026, 1, 1), None)


def test_result_is_utc_aware():
    out = UTCDateTime().process_result_value(datetime(2026, 1, 1), None)
    assert out.tzinfo == timezone.utc
