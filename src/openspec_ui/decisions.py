"""The decisions of a repo: `openspec/decisions.yaml` in its OpenSpec root, beside `milestones.yaml`.

The file is the record; nothing here needs the database. It may be edited by hand, so it is read again every time and checked,
and a file that does not hold decisions is reported and never overwritten. Writing adds an entry or fills a pending one; an entry
that is resolved is never changed. YAML comments are not kept when the file is rewritten.

Writers take turns: each holds a lock while it reads and writes the file, and never while a question waits for its answer. Only
this module takes it; an edit by hand or by an agent does not.
"""

from __future__ import annotations

import fcntl
import hashlib
import os
import tempfile
import time
import uuid
from contextlib import contextmanager
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any, Iterator, Optional

import yaml

PENDING, ANSWERED, APPROVED = "pending", "answered", "approved"
STATUSES = (PENDING, ANSWERED, APPROVED)
LOCK_WAIT = 10.0  # seconds; a writer holds the lock for milliseconds


class DecisionError(RuntimeError):
    """The decisions cannot be read or changed; the message is safe to show."""


def file_of(root: Path) -> Path:
    return root / "openspec" / "decisions.yaml"


def fingerprint(text: str) -> str:
    return "sha256:" + hashlib.sha256(text.encode("utf-8")).hexdigest()


def approvable(document: str) -> bool:
    """A proposal, design, task list or spec delta. Exploration notes are not something to approve."""
    return document in ("proposal", "design", "tasks") or document.startswith("specs/")


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


# --- reading

def _text(value: Any) -> str:
    if isinstance(value, bool):  # an unquoted yes or no, written by hand
        return "yes" if value else "no"
    return value.isoformat() if isinstance(value, (date, datetime)) else str(value)


def questions_of(entry: dict[str, Any]) -> list[dict[str, Any]]:
    """What an entry asks. By hand, `question: text` with `options: [a, b]` is enough."""
    raw = entry.get("questions")
    if raw is None and entry.get("question") is not None:
        raw = [entry]
    found = []
    for q in raw if isinstance(raw, list) else []:
        if not isinstance(q, dict) or not _text(q.get("question") or "").strip():
            raise DecisionError("a question has no text")
        options = q.get("options") or []
        if not isinstance(options, list) or any(isinstance(o, dict) and "label" not in o for o in options):
            raise DecisionError("`options` must be a list")
        found.append({"question": _text(q["question"]), "multiSelect": q.get("multiSelect") is True,
                      "options": [{"label": _text(o["label"]), "description": _text(o.get("description") or "")}
                                  if isinstance(o, dict) else {"label": _text(o), "description": ""} for o in options]})
    return found


def _check(entry: Any, number: int) -> None:
    def bad(why: str) -> DecisionError:
        return DecisionError(f"entry {number}: {why}")

    if not isinstance(entry, dict):
        raise bad("is not a set of fields")
    if entry.get("id") in (None, ""):
        raise bad("has no `id`")
    if entry.get("status") not in STATUSES:
        raise bad(f"`status` must be one of {', '.join(STATUSES)}")
    try:
        asked = questions_of(entry)
    except DecisionError as e:
        raise bad(str(e)) from None
    if entry["status"] == PENDING and not asked:
        raise bad("is pending but has no `question`")


def _load(root: Path) -> list[dict[str, Any]]:
    path = file_of(root)
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return []
    except (OSError, UnicodeDecodeError, yaml.YAMLError, ValueError) as e:  # ValueError: an impossible date
        raise DecisionError(f"{path} cannot be read: {e}") from None
    if data is None:
        return []
    entries = data.get("decisions") if isinstance(data, dict) else None
    if entries is None and isinstance(data, dict) and "decisions" in data:
        return []
    if not isinstance(entries, list) or set(data) != {"decisions"}:
        raise DecisionError(f"{path} cannot be read: it must hold one list named `decisions`")
    try:
        for number, entry in enumerate(entries, 1):
            _check(entry, number)
        ids = [_text(e["id"]) for e in entries]
        if twice := next((i for i in ids if ids.count(i) > 1), None):
            raise DecisionError(f"two entries have the id {twice}")
    except DecisionError as e:
        raise DecisionError(f"{path} cannot be read: {e}") from None
    return entries


def _shown(entry: dict[str, Any]) -> dict[str, Any]:
    """An entry as a page gets it: every known field, as text."""
    answers = entry.get("answers")
    if answers is None and entry.get("answer") is not None:
        answers = entry["answer"]
    asked = questions_of(entry)
    if answers is not None and not isinstance(answers, dict):  # `answer: text`, by hand
        answers = {asked[0]["question"] if asked else "Answer": answers}
    return {**{key: None if entry.get(key) is None else _text(entry[key]) for key in
               ("id", "change", "stage", "document", "asked_by", "asked_at", "status", "by", "at", "comment", "fingerprint",
                "conversation")},
            "questions": asked, "answers": None if answers is None else {_text(q): _text(a) for q, a in answers.items()}}


def listed(root: Path) -> list[dict[str, Any]]:
    """Every decision, pending ones first in the order asked, then the others, newest first."""
    entries = [_shown(e) for e in _load(root)]
    return [e for e in entries if e["status"] == PENDING] + [e for e in reversed(entries) if e["status"] != PENDING]


def pending_count(root: Path) -> int:
    return sum(e["status"] == PENDING for e in _load(root))


def pending(root: Path, decision_id: str) -> dict[str, Any]:
    found = next((e for e in listed(root) if e["id"] == decision_id), None)
    if found is None:
        raise DecisionError("There is no such decision")
    if found["status"] != PENDING:
        raise DecisionError("That decision has already been made")
    return found


def approval(root: Path, change: str, document: str, current: str) -> Optional[dict[str, Any]]:
    """The latest approval of a document, and whether the document changed since; `current` is its fingerprint now."""
    for e in listed(root):
        if e["status"] == APPROVED and (e["change"], e["document"]) == (change, document):
            return {"by": e["by"], "at": e["at"], "changed": e["fingerprint"] != current}
    return None


# --- writing

def _git_dir(folder: Path) -> Optional[Path]:
    """The `.git` folder of the checkout that holds `folder`, if any."""
    for parent in (folder, *folder.parents):
        found = parent / ".git"
        if found.is_dir():
            return found
        if found.is_file():  # a worktree: the file names the folder
            named = Path(found.read_text(encoding="utf-8").strip().removeprefix("gitdir:").strip())
            return named if named.is_absolute() else (parent / named).resolve()
    return None


def lock_file(root: Path) -> Path:
    """A file of its own, since saving replaces `decisions.yaml`. In `.git`, so it is never committed and every engine that
    uses this checkout finds the same one."""
    path = file_of(root).resolve()
    git = _git_dir(path.parent)
    if git is None:
        return path.with_name(".decisions.lock")
    return git / f"openspec-ui-decisions-{hashlib.sha256(str(path).encode()).hexdigest()[:12]}.lock"  # one per store


@contextmanager
def _locked(root: Path) -> Iterator[None]:
    """Hold the lock; the system frees it when the process ends, however it ends."""
    try:
        path = lock_file(root)
        fd = os.open(path, os.O_RDWR | os.O_CREAT, 0o644)
    except OSError as e:
        raise DecisionError(f"the decisions cannot be locked: {e}") from None
    try:
        end = time.monotonic() + LOCK_WAIT
        while True:
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if time.monotonic() >= end:
                    raise DecisionError(f"another process is writing {file_of(root)}; nothing was changed, try again") from None
                time.sleep(0.02)
            except OSError as e:
                raise DecisionError(f"the decisions cannot be locked: {e}") from None
        yield
    finally:
        os.close(fd)


def _save(root: Path, entries: list[dict[str, Any]]) -> None:
    path = file_of(root).resolve()  # a link stays a link
    text = yaml.safe_dump({"decisions": entries}, sort_keys=False, allow_unicode=True, width=120)
    tmp = None
    try:
        mode = path.stat().st_mode & 0o777 if path.exists() else 0o644
        fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".decisions-", suffix=".tmp")
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(text)
        os.chmod(tmp, mode)
        os.replace(tmp, path)
    except OSError as e:
        if tmp:
            Path(tmp).unlink(missing_ok=True)
        raise DecisionError(f"{path} cannot be written: {e}") from None


def _add(root: Path, entry: dict[str, Any]) -> dict[str, Any]:
    with _locked(root):
        entries = _load(root)
        _check(entry, len(entries) + 1)
        _save(root, [*entries, entry])
    return entry


def ask(root: Path, decision_id: str, questions: list[dict[str, Any]], change: Optional[str], stage: str,
        conversation: str) -> None:
    """Record a question of the agent as pending."""
    _add(root, {"id": decision_id, "change": change, "stage": stage, "asked_by": "agent", "asked_at": now(), "status": PENDING,
                "conversation": conversation, "questions": questions_of({"questions": questions})})


def resolve(root: Path, decision_id: str, answers: dict[str, str], user: str) -> None:
    """Fill a pending entry with the user's answer."""
    with _locked(root):
        pending(root, decision_id)
        entries = _load(root)
        entry = next(e for e in entries if _text(e["id"]) == decision_id)
        entry.update(status=ANSWERED, answers=dict(answers), by=user, at=now())
        _save(root, entries)


def approve(root: Path, change: str, document: str, stage: str, mark: str, user: str) -> None:
    """Add an approval of one document as it is now; `mark` is its fingerprint."""
    _add(root, {"id": uuid.uuid4().hex, "change": change, "stage": stage, "document": document, "asked_by": "user",
                "status": APPROVED, "fingerprint": mark, "by": user, "at": now()})
