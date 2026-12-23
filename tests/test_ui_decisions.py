"""The links above a document and the Decisions view, over the real engine API."""
import pytest

import chat_helpers as h
from openspec_ui import decisions as d
from test_decisions import ANSWER, ASK
from test_ui_console import all_text, chat_page, chat_text, entry, finish, links, make, refresh, view  # noqa: F401

KEY = "demo_add-x_"


@pytest.fixture
def world(make):  # noqa: F811
    w = make([h.say("ok")])
    w.folder = w.base / "demo" / "openspec" / "changes" / "add-x"
    (w.folder / "proposal.md").write_text("Because.")
    return w


def changes(w):
    return view(refresh(chat_page(w)), "changes")


def keys(at, prefix):
    return sorted(b.key.removeprefix(prefix + KEY) for b in at.main.button if b.key.startswith(prefix))


@pytest.mark.parametrize("document", ["proposal", "specs/greeting"])
def test_a_document_is_approved_and_shows_a_later_edit(world, document):
    at = changes(world)
    assert keys(at, "doc_approve_") == ["proposal", "specs/greeting", "tasks"]  # one for each, none for all together
    assert not [b for b in at.main.button if "all" in b.label.lower()]
    at.button(key=f"doc_approve_{KEY}{document}").click().run()
    assert "Approved on" in all_text(at) and document not in keys(at, "doc_approve_")
    assert [(e["change"], e["document"]) for e in d.listed(world.base / "demo")] == [("add-x", document)]
    path = world.folder / (f"{document}.md" if document == "proposal" else f"{document}/spec.md")
    path.write_text("Something else.")
    at.run()
    assert "Changed since it was approved on" in all_text(at) and document in keys(at, "doc_approve_")


def test_the_links_are_above_the_text(world):
    tab = next(t for t in changes(world).tabs if t.label == "proposal")
    order = [type(e).__name__ for e in tab]
    assert order.index("Button") < order.index("Markdown")


def test_a_change_is_requested_for_one_document(world):
    at = changes(world)
    at.button(key=f"doc_request_{KEY}proposal").click().run()
    assert "say what should change" in " ".join(e.value for e in at.error) and not world.agent.calls
    at.text_area(key=f"doc_comment_{KEY}proposal_0").input("Name the users.")
    at.button(key=f"doc_request_{KEY}proposal").click().run()
    assert not at.exception and at.text_area(key=f"doc_comment_{KEY}proposal_1").value == ""
    finish(world, at, change="add-x")
    prompt = world.agent.calls[0].prompt
    assert "Name the users." in prompt and "the proposal document" in prompt and "/openspec-update-change add-x" in prompt


def test_an_archived_change_takes_no_requests_and_a_broken_file_no_approvals(world):
    archive = world.folder.parent / "archive"
    archive.mkdir()
    world.folder.rename(archive / "2026-01-02-add-x")
    d.file_of(world.base / "demo").write_text("oops")
    at = changes(world)
    assert not keys(at, "doc_request_") and not keys(at, "doc_approve_")
    assert "Approvals cannot be shown" in all_text(at) and "Because." in all_text(at)


def test_no_decisions_and_an_unusable_file(world):
    at = view(chat_page(world), "decisions")  # no roadmap yet: not needed
    assert "No decisions yet" in all_text(at)
    d.file_of(world.base / "demo").write_text("oops")
    at.run()
    assert "one list named" in " ".join(e.value for e in at.error) and "left as it is" in all_text(at)


def test_pending_ones_come_first_with_their_number_and_are_answered(world):
    d.approve(world.base / "demo", "add-x", "tasks", "design", "m", "local")
    d.file_of(world.base / "demo").write_text(
        d.file_of(world.base / "demo").read_text() + "- {id: byhand, change: add-y, status: pending, question: 'Ship *it*?', options: [now, later]}\n")
    at = view(chat_page(world), "decisions")
    assert at.selectbox(key="roadmap_view").options[-1] == "Decisions (1)"
    listed = links(at.main)
    assert len(listed) == 2 and "Ship \\*it\\*?" in listed[0].label and "tasks approved" in listed[1].label
    assert at.query_params["item"] == "byhand" and "change add\\-y" in all_text(at) and "outside the Console" in all_text(at)
    assert at.radio(key="decision_q_byhand_0").options == ["now", "later", "Other (type below)"]
    at.button(key="decision_answer_byhand").click().run()
    assert "Answer every question" in " ".join(e.value for e in at.error)
    at.text_input(key="decision_q_byhand_0_other").input("next week")
    at.button(key="decision_answer_byhand").click().run()
    assert at.selectbox(key="roadmap_view").options[-1] == "Decisions" and "next week" in all_text(at)
    assert at.query_params["item"] == "byhand" and not world.agent.calls


def test_the_agents_question_is_answered_in_the_view_while_the_chat_shows_it_too(make):  # noqa: F811
    w = make([("ask", "AskUserQuestion", ASK)])
    at = chat_page(w)
    at.chat_input[0].set_value("go").run()
    item = w.waiting()
    at = view(at, "decisions")
    assert not at.exception, at.exception
    assert at.selectbox(key="roadmap_view").options[-1] == "Decisions (1)"
    assert at.radio(key=f"chat_q_{item['id']}_0") and "one file" in all_text(at)
    at.radio(key=f"decision_q_{item['id']}_0").set_value("Files")
    at.button(key=f"decision_answer_{item['id']}").click().run()
    at = finish(w, at)
    assert w.agent.replies[0].updated_input["answers"] == ANSWER and "Answered: Files" in chat_text(at)


def test_a_new_question_redraws_an_open_page():
    from openspec_ui.ui.chat_panel import changed

    seen = {"session": "s", "last_seq": 1, "running": True, "accept_all": False, "pending": [], "decisions": {"pending": 0}}
    assert changed(seen, {**seen, "decisions": {"pending": 1}}) and not changed(seen, {**seen, "last_seq": 9})
