"""Audit trail: committed decision files (canonical) and the DB index built from them.

Decision file = `---` header of `key: <json value>` lines, `---`, then the comment text.
Files are append-only: a new decision always creates a new numbered file.
"""

from __future__ import annotations

import json
import re
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

from .db.models import Decision, Run, TestEvidence
from .db.repository import Repository
from .runner.worktree import commit_paths, git

DECISIONS_DIR = "decisions"
_FILE_RE = re.compile(r"^(\d{3})-([a-z_]+)-([a-z_]+)\.md$")


def decisions_dir(run: Run) -> Path:
    return Path(run.worktree_path) / "openspec" / "changes" / run.change_name / DECISIONS_DIR


def _render(fields: dict[str, Any], body: str) -> str:
    head = "\n".join(f"{k}: {json.dumps(v)}" for k, v in fields.items())
    return f"---\n{head}\n---\n{body}\n"


def parse_decision_file(text: str) -> tuple[dict[str, Any], str]:
    m = re.match(r"^---\n(.*?)\n---\n(.*)$", text, re.DOTALL)
    if not m:
        raise ValueError("not a decision file")
    fields = {}
    for line in m.group(1).splitlines():
        key, _, value = line.partition(": ")
        fields[key] = json.loads(value)
    return fields, m.group(2).rstrip("\n")


class AuditWriter:
    """Engine `decision_writer`: writes + commits the decision file, returns the decision."""

    def __init__(self, repo: Repository) -> None:
        self._repo = repo

    def __call__(self, run: Run, decision: Decision) -> Decision:
        d = decisions_dir(run)
        d.mkdir(parents=True, exist_ok=True)
        n = len([p for p in d.iterdir() if _FILE_RE.match(p.name)]) + 1
        stem = f"{n:03d}-{decision.gate}-{decision.type}"
        files = []

        fields: dict[str, Any] = {
            "decision_id": str(decision.id),
            "run_id": str(run.id),
            "change": run.change_name,
            "gate": decision.gate,
            "type": decision.type,
            "user_id": decision.user_id,
            "workspace_id": decision.workspace_id,
            "decided_at": decision.created_at.astimezone(timezone.utc).isoformat(),
        }
        if decision.evidence_id:
            ev = self._repo.get_test_evidence(decision.evidence_id)
            if ev is not None:
                out_file = d / f"{stem}-evidence.txt"
                out_file.write_text(ev.output)
                files.append(out_file)
                fields.update(
                    evidence_id=str(ev.id),
                    evidence_command=ev.command,
                    evidence_exit_code=ev.exit_code,
                    evidence_file=out_file.name,
                    evidence_recorded_at=ev.created_at.astimezone(timezone.utc).isoformat(),
                )
        path = d / f"{stem}.md"
        path.write_text(_render(fields, decision.comment or ""))
        files.append(path)
        sha = commit_paths(Path(run.worktree_path), files, f"openspec-ui: decision {decision.type} at {decision.gate}")
        decision.file_path = str(path.relative_to(run.worktree_path))
        decision.commit_sha = sha
        return decision


@dataclass
class ReindexReport:
    restored_decisions: list[str] = field(default_factory=list)
    restored_evidence: list[str] = field(default_factory=list)
    restored_runs: list[str] = field(default_factory=list)
    discrepancies: list[str] = field(default_factory=list)


def reindex_change(repo: Repository, change_dir: Path) -> ReindexReport:
    """Rebuild DB decision history for one change from its committed decision files.

    Files win: a DB row that disagrees with its file is corrected and reported.
    """
    report = ReindexReport()
    d = Path(change_dir) / DECISIONS_DIR
    if not d.is_dir():
        return report
    # worktree root = <wt>/openspec/changes/<name>
    worktree = Path(change_dir).resolve().parents[2]
    for p in sorted(d.iterdir()):
        if not _FILE_RE.match(p.name):
            continue
        f, comment = parse_decision_file(p.read_text())
        run_id, dec_id = uuid.UUID(f["run_id"]), uuid.UUID(f["decision_id"])
        if repo.get_run(run_id) is None:
            branch = git(worktree, "rev-parse", "--abbrev-ref", "HEAD")
            repo.add_run(Run(
                id=run_id, user_id=f["user_id"], workspace_id=f["workspace_id"], change_name=f["change"],
                target_repo=str(worktree), branch=branch, worktree_path=str(worktree), state="imported",
            ))
            report.restored_runs.append(str(run_id))
        evidence_id = None
        if "evidence_id" in f:
            evidence_id = uuid.UUID(f["evidence_id"])
            if repo.get_test_evidence(evidence_id) is None:
                repo.add_test_evidence(TestEvidence(
                    id=evidence_id, run_id=run_id, user_id=f["user_id"], workspace_id=f["workspace_id"],
                    command=f["evidence_command"], exit_code=f["evidence_exit_code"],
                    output=(d / f["evidence_file"]).read_text(),
                    created_at=datetime.fromisoformat(f["evidence_recorded_at"]),
                ))
                report.restored_evidence.append(str(evidence_id))
        existing = {x.id: x for x in repo.list_decisions(run_id)}.get(dec_id)
        rel = str(p.relative_to(worktree))
        if existing is None:
            repo.add_decision(Decision(
                id=dec_id, run_id=run_id, user_id=f["user_id"], workspace_id=f["workspace_id"], gate=f["gate"],
                type=f["type"], comment=comment or None, file_path=rel, evidence_id=evidence_id,
                created_at=datetime.fromisoformat(f["decided_at"]),
            ))
            report.restored_decisions.append(str(dec_id))
        else:
            diffs = [
                name for name, mine, theirs in (
                    ("gate", existing.gate, f["gate"]), ("type", existing.type, f["type"]),
                    ("user_id", existing.user_id, f["user_id"]), ("comment", existing.comment or "", comment),
                ) if mine != theirs
            ]
            if diffs:
                report.discrepancies.append(f"{p.name}: database differs from file in {', '.join(diffs)}; file wins")
                existing.gate, existing.type, existing.user_id = f["gate"], f["type"], f["user_id"]
                existing.comment = comment or None
                repo.update_decision(existing)
    return report
