"""Serialize a run's trace with honest labelling (spec: audit-trail, "Honest trace scope")."""

from __future__ import annotations

from typing import Sequence

from .db.models import Event

TRACE_SCOPE = "agent messages and actions as emitted by the agent; internal reasoning is not captured"


def render_trace(events: Sequence[Event]) -> dict:
    return {
        "scope": TRACE_SCOPE,
        "events": [
            {
                "seq": e.seq,
                "stage": e.stage,
                "kind": e.kind,
                "commit_sha": e.commit_sha,
                "at": e.created_at.isoformat(),
                "data": e.payload,
            }
            for e in sorted(events, key=lambda x: x.seq)
        ],
    }
