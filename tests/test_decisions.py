"""The decisions file, the agent's questions in it, and approvals, through the module and the HTTP API."""
import multiprocessing
import os
import subprocess
import time

import pytest
import yaml

import chat_helpers as h
from openspec_ui import decisions as d
from test_chat import make  # noqa: F401

ASK = {"questions": [{"question": "Which store?", "header": "Store", "multiSelect": False,
                      "options": [{"label": "SQLite", "description": "one file"}, {"label": "Files"}]}]}
ANSWER = {"Which store?": "Files"}


@pytest.fixture
def root(tmp_path):
    (tmp_path / "openspec").mkdir()
    return tmp_path


def raw(root):
    return yaml.safe_load(d.file_of(root).read_text())["decisions"]


def ask(root, name="q1", change="add-x"):
    d.ask(root, name, ASK["questions"], change, "design", "s-1")


# --- the file

def test_a_missing_or_empty_file_means_no_decisions(root):
    assert d.listed(root) == [] and d.pending_count(root) == 0 and not d.file_of(root).exists()
    for text in ("", "decisions:\n", "decisions: []\n"):
        d.file_of(root).write_text(text)
        assert d.listed(root) == []


@pytest.mark.parametrize("text, why", [
    ("decisions: [", "cannot be read"), ("- a\n", "one list named"), ("decisions: x\n", "one list named"),
    ("decisions: []\nother: 1\n", "one list named"), ("decisions: [x]\n", "entry 1"),
    ("decisions: [{status: pending, question: q}]\n", "no `id`"), ("decisions: [{id: a, status: maybe}]\n", "`status`"),
    ("decisions: [{id: a, status: pending}]\n", "no `question`"),
    ("decisions: [{id: a, status: pending, question: q, options: x}]\n", "`options`"),
    ("decisions: [{id: a, status: approved}, {id: a, status: approved}]\n", "two entries"),
    ("decisions: [{id: a, status: approved, at: 2026-13-45}]\n", "month must be"),
])
def test_an_invalid_file_is_reported_and_never_overwritten(root, text, why):
    d.file_of(root).write_text(text)
    for call in (lambda: d.listed(root), lambda: ask(root), lambda: d.resolve(root, "a", {}, "u"),
                 lambda: d.approve(root, "c", "design", "design", "m", "u")):
        with pytest.raises(d.DecisionError, match=why):
            call()
    assert d.file_of(root).read_text() == text


def test_entries_are_added_and_earlier_ones_stay_as_they_were(root):
    ask(root)
    d.resolve(root, "q1", ANSWER, "wen")
    first = raw(root)[0]
    assert (first["status"], first["answers"], first["by"], first["change"], first["stage"], first["asked_by"]) == (
        "answered", ANSWER, "wen", "add-x", "design", "agent")
    assert first["at"].endswith("+00:00")
    ask(root, "q2")  # the same change and stage again
    assert raw(root)[0] == first and [e["status"] for e in raw(root)] == ["answered", "pending"]
    assert [e["id"] for e in d.listed(root)] == ["q2", "q1"]  # pending first
    assert not [p for p in d.file_of(root).parent.iterdir() if p.name.startswith(".decisions-")]


def test_only_a_pending_entry_can_be_filled(root):
    ask(root)
    d.resolve(root, "q1", ANSWER, "wen")
    before = d.file_of(root).read_text()
    with pytest.raises(d.DecisionError, match="already been made"):
        d.resolve(root, "q1", {"Which store?": "other"}, "wen")
    with pytest.raises(d.DecisionError, match="no such"):
        d.resolve(root, "nope", ANSWER, "wen")
    assert d.file_of(root).read_text() == before


def test_an_entry_written_by_hand_is_read_and_its_other_fields_are_kept(root):
    d.file_of(root).write_text("decisions:\n- id: 7\n  status: pending\n  question: Ship it?\n  options: [yes, no]\n"
                               "  asked_at: 2026-01-02\n  mine: kept\n")
    e = d.listed(root)[0]
    assert (e["id"], e["asked_at"], e["conversation"]) == ("7", "2026-01-02", None)
    assert [o["label"] for o in e["questions"][0]["options"]] == ["yes", "no"]
    d.resolve(root, "7", {"Ship it?": "yes"}, "wen")
    assert raw(root)[0]["mine"] == "kept" and d.listed(root)[0]["answers"] == {"Ship it?": "yes"}


def test_the_file_keeps_its_mode_and_a_link_stays_a_link(root):
    real = root / "real.yaml"
    real.write_text("decisions: []\n")
    real.chmod(0o640)
    os.symlink(real, d.file_of(root))
    ask(root)
    assert d.file_of(root).is_symlink() and real.stat().st_mode & 0o777 == 0o640 and "q1" in real.read_text()


# --- approvals

def docs(w):
    got = w.http.get("/roadmap/document", params={"repo": "demo", "kind": "change", "name": "add-x"}).json()
    return {x["label"]: x for x in got["documents"]}


def approve(w, document, mark=None, change="add-x"):
    mark = mark or docs(w)[document]["fingerprint"]
    return w.http.post("/decisions/approve", json={"repo": "demo", "change": change, "document": document, "fingerprint": mark})


@pytest.fixture
def world(make):  # noqa: F811
    w = make([h.say("ok")], [h.say("ok")])
    w.folder = w.base / "demo" / "openspec" / "changes" / "add-x"
    (w.folder / "proposal.md").write_text("Because.")
    (w.folder / "explore.md").write_text("Notes.")
    w.http.post("/roadmap/refresh", json={"repo": "demo"})
    return w


def test_one_document_is_approved_and_an_edit_afterwards_shows(world):
    assert docs(world)["proposal"]["approval"] is None
    assert approve(world, "proposal").status_code == 201
    found = docs(world)
    assert found["proposal"]["approval"]["changed"] is False and found["proposal"]["approval"]["by"] == "local"
    assert found["tasks"]["approval"] is None and found["specs/greeting"]["approval"] is None  # each on its own
    entry = raw(world.base / "demo")[0]
    assert (entry["change"], entry["document"], entry["status"], entry["asked_by"]) == ("add-x", "proposal", "approved", "user")
    (world.folder / "proposal.md").write_text("Because of more.")
    assert docs(world)["proposal"]["approval"]["changed"] is True
    assert approve(world, "proposal").status_code == 201
    assert docs(world)["proposal"]["approval"]["changed"] is False and raw(world.base / "demo")[0] == entry


def test_what_was_not_seen_or_is_not_a_document_is_not_approved(world):
    seen = docs(world)["proposal"]["fingerprint"]
    (world.folder / "proposal.md").write_text("Edited meanwhile.")
    assert "changed since" in approve(world, "proposal", seen).json()["detail"]
    for document in ("explore", "design", "../x"):  # notes, not written, not a document
        assert approve(world, document, "sha256:x").status_code == 422
    assert "fingerprint" not in docs(world)["explore"]
    many = world.http.post("/decisions/approve", json={"repo": "demo", "change": "add-x", "document": ["proposal", "tasks"], "fingerprint": "x"})
    assert many.status_code == 422 and not d.file_of(world.base / "demo").exists()


def test_an_approval_still_shows_after_archiving(world):
    approve(world, "proposal")
    archive = world.folder.parent / "archive"
    archive.mkdir()
    world.folder.rename(archive / "2026-01-02-add-x")
    world.http.post("/roadmap/refresh", json={"repo": "demo"})
    assert docs(world)["proposal"]["approval"]["changed"] is False


def test_an_invalid_file_is_shown_everywhere_and_blocks_no_reading(world):
    d.file_of(world.base / "demo").write_text("decisions: x\n")
    got = world.http.get("/decisions", params={"repo": "demo"}).json()
    assert "one list named" in got["error"] and got["entries"] == []
    assert "one list named" in world.view()["decisions"]["error"]
    assert docs(world)["proposal"]["text"] == "Because." and approve(world, "proposal").status_code == 422
    assert d.file_of(world.base / "demo").read_text() == "decisions: x\n"


# --- request change

def request(w, comment="Say why.", document="proposal", change="add-x"):
    return w.post("request-change", change=change, document=document, comment=comment)


def test_a_requested_change_reaches_the_agent_with_the_document_and_comment(world):
    assert request(world, document="specs/greeting").status_code == 202
    world.wait()
    prompt = world.agent.calls[0].prompt
    assert prompt.startswith("/openspec-update-change add-x (store `demo`)\n") and "Say why." in prompt
    assert "specs/greeting document (`openspec/changes/add-x/specs/greeting/spec.md`)" in prompt
    assert not d.file_of(world.base / "demo").exists()


def test_a_request_needs_a_comment_and_a_written_document(world):
    assert request(world, " ").status_code == 422 and request(world, document="design").status_code == 422
    assert not world.agent.calls


# --- the agent's questions

def entries(w):
    return w.http.get("/decisions", params={"repo": "demo"}).json()["entries"]


def decide(w, entry, answers=ANSWER):
    return w.http.post("/decisions/answer", json={"repo": "demo", "id": entry["id"], "answers": answers})


@pytest.mark.parametrize("where", ["chat", "decisions"])
def test_a_question_is_pending_until_answered_in_either_place(make, where):  # noqa: F811
    w = make([("ask", "AskUserQuestion", ASK), h.say("on it")])
    w.send("go", change="add-x")
    item = w.waiting()
    entry = entries(w)[0]
    assert (entry["id"], entry["status"], entry["change"], entry["asked_by"]) == (item["id"], "pending", "add-x", "agent")
    assert entry["questions"][0]["options"][0] == {"label": "SQLite", "description": "one file"}
    assert w.view()["decisions"] == {"pending": 1, "error": None} and w.view()["running"]
    assert decide(w, entry, {}).status_code == 422 and entries(w)[0]["status"] == "pending"
    r = w.post("answer", id=item["id"], answers=ANSWER) if where == "chat" else decide(w, entry)
    assert r.status_code == 200
    view = w.wait()
    assert w.agent.replies[0].updated_input["answers"] == ANSWER and len(w.agent.calls) == 1
    assert entries(w)[0]["status"] == "answered" and entries(w)[0]["answers"] == ANSWER and entries(w)[0]["by"] == "local"
    assert "answer" in h.kinds(view) and view["decisions"]["pending"] == 0


def test_a_permission_request_is_logged_and_adds_no_entry(make):  # noqa: F811
    w = make([("ask", "Bash", {"command": "x"})])
    w.send()
    w.post("answer", id=w.waiting()["id"], decision="once")
    assert "permission_answer" in h.kinds(w.wait()) and not d.file_of(w.base / "demo").exists()


def test_an_answer_after_a_restart_goes_to_the_same_conversation(make):  # noqa: F811
    w = make([("ask", "AskUserQuestion", ASK)], [h.say("thanks")])
    w.send("go", change="add-x")
    w.waiting()
    session = w.view()["session"]
    w.stop()
    w.start()
    entry = entries(w)[0]
    assert entry["status"] == "pending" and not w.view()["pending"]
    assert decide(w, entry).json() == {"answered": True, "sent": True}
    view = w.wait()
    call = w.agent.calls[1]
    assert view["session"] == session and call.session_id == "fake-1"
    assert "Which store?" in call.prompt and "Answer: Files" in call.prompt and "selected change is `add-x`" in call.prompt
    assert entries(w)[0]["answers"] == ANSWER
    assert decide(w, entry).status_code == 422 and len(w.agent.calls) == 2  # only once


def test_an_answer_that_cannot_be_sent_stays_pending(make):  # noqa: F811
    w = make([("ask", "AskUserQuestion", ASK)], [("ask", "Bash", {"command": "x"})])
    w.send()
    w.waiting()
    w.post("stop")
    w.wait()
    w.send("something else")
    w.waiting()
    assert decide(w, entries(w)[0]).status_code == 409 and entries(w)[0]["status"] == "pending"


def test_an_entry_from_outside_is_recorded_and_starts_no_agent(make):  # noqa: F811
    w = make()
    d.file_of(w.base / "demo").write_text("decisions:\n- {id: a, status: pending, question: 'Which store?'}\n")
    assert w.view()["decisions"]["pending"] == 1
    assert decide(w, entries(w)[0]).json() == {"answered": True, "sent": False}
    assert not w.agent.calls and entries(w)[0]["status"] == "answered"


def test_an_unusable_file_does_not_keep_the_answer_from_the_agent(make):  # noqa: F811
    w = make([("ask", "AskUserQuestion", ASK)])
    d.file_of(w.base / "demo").write_text("oops")
    w.send()
    item = w.waiting()
    assert "could not be recorded" in w.view()["warning"]
    w.post("answer", id=item["id"], answers=ANSWER)
    w.wait()
    assert w.agent.replies[0].allow and d.file_of(w.base / "demo").read_text() == "oops"


def test_decisions_do_not_need_the_database(make):  # noqa: F811
    w = make([("ask", "AskUserQuestion", ASK)])
    w.send()
    w.post("answer", id=w.waiting()["id"], answers=ANSWER)
    w.wait()
    w.repo.chat_events = w.repo.open_chat = None  # any use of the log would fail
    assert entries(w)[0]["answers"] == ANSWER


# --- writers take turns

def _add_many(args):
    root, who = args
    for n in range(15):
        d.ask(root, f"{who}-{n}", ASK["questions"], None, "design", "s")


def _hold(root, ready):
    with d._locked(root):
        ready.set()
        time.sleep(60)


@pytest.fixture
def checkout(tmp_path):
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    (tmp_path / "ui" / "openspec").mkdir(parents=True)
    return tmp_path / "ui"


def test_processes_that_write_at_once_lose_no_entry(checkout):
    with multiprocessing.get_context("spawn").Pool(4) as pool:
        pool.map(_add_many, [(checkout, who) for who in "abcd"])
    assert len(d.listed(checkout)) == 60
    status = subprocess.run(["git", "status", "--porcelain", "-uall"], cwd=checkout, capture_output=True, text=True).stdout
    assert status.split() == ["??", "ui/openspec/decisions.yaml"]


def test_a_writer_waits_a_limited_time_and_a_killed_one_blocks_nobody(checkout, monkeypatch):
    monkeypatch.setattr(d, "LOCK_WAIT", 0.2)
    ctx = multiprocessing.get_context("spawn")
    ready = ctx.Event()
    holder = ctx.Process(target=_hold, args=(checkout, ready))
    holder.start()
    assert ready.wait(20)
    with pytest.raises(d.DecisionError, match="nothing was changed"):
        ask(checkout)
    assert d.listed(checkout) == []
    holder.kill()
    holder.join()
    ask(checkout)
    assert d.pending_count(checkout) == 1  # and it stays pending without holding anything
    d.approve(checkout, "other", "design", "design", "m", "u")


def test_each_store_of_a_checkout_has_its_own_lock(checkout):
    assert d.lock_file(checkout) != d.lock_file(checkout.parent / "other") and d.lock_file(checkout).parent.name == ".git"
