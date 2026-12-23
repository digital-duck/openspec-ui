"""The Console page over the real engine API, with `graph-store` stubbed."""
from dataclasses import replace
from datetime import date
from pathlib import Path
from urllib.parse import parse_qs

import pytest
from fastapi.testclient import TestClient
from sqlmodel import SQLModel
from streamlit.testing.v1 import AppTest

import chat_helpers as h
import roadmap_stub as stub
from helpers import settings_for
from openspec_ui.api import create_app
from openspec_ui.db.repository import SqlRepository
from openspec_ui.db.session import make_engine
from openspec_ui.ui.client import ApiClient

APP = str(Path(__file__).parents[1] / "src" / "openspec_ui" / "ui" / "app.py")


@pytest.fixture
def base(tmp_path):
    folder = tmp_path / "stores"
    folder.mkdir()
    stub.make_store(folder)
    return folder


@pytest.fixture
def client(tmp_path, base):
    settings = replace(settings_for(tmp_path), graph_store_binary=stub.graph_store(base))
    db = make_engine(settings)
    SQLModel.metadata.create_all(db)
    with TestClient(create_app(SqlRepository(db), settings)) as http:
        yield ApiClient("http://engine.test", http=http)


def page(client, repo="demo") -> AppTest:
    at = AppTest.from_file(APP, default_timeout=30)
    at.session_state["_client"] = client
    at.run()
    if repo:
        at.selectbox(key="roadmap_repo").set_value(repo).run()
    assert not at.exception, at.exception
    return at


def all_text(at) -> str:
    kinds = ("markdown", "caption", "error", "success", "info", "warning", "subheader", "header")
    return " | ".join(str(getattr(e, "value", "")) for kind in kinds for e in getattr(at, kind))


def rows(at) -> list[dict]:
    return [row for table in at.dataframe for row in table.value.to_dict("records")]


def refresh(at) -> AppTest:
    return at.button(key="roadmap_refresh").click().run()


def snapshot(at, name) -> AppTest:
    at.text_input(key="roadmap_snapshot_name").input(name)
    return at.button(key="roadmap_snapshot").click().run()


def target(base) -> Path:
    return base / "demo" / "openspec" / "roadmap.graph.yaml"


# --- picker, not generated, errors

def test_the_picker_lists_only_registered_repos(client):
    at = page(client, repo=None)
    picker = at.selectbox(key="roadmap_repo")
    assert list(picker.options) == ["demo", "nocode"] and picker.value == "demo"
    assert [t.label for t in at.text_input] == ["Snapshot name", "Change to save into"]  # no box for a path


def test_an_unregistered_link_shows_nothing_from_it(client, base):
    refresh(page(client))
    at = AppTest.from_file(APP, default_timeout=30)
    at.session_state["_client"] = client
    at.query_params.update({"repo": str(base / "demo"), "view": "specs"})
    at.run()
    assert not at.exception, at.exception
    assert "not a registered repo" in all_text(at) and "graph-store register" in all_text(at)
    assert at.selectbox(key="roadmap_repo").value is None and not at.main.subheader and not at.chat_input
    at.selectbox(key="roadmap_repo").set_value("demo").run()
    assert "greeting" in [s.value for s in at.main.subheader]


def test_not_generated_points_to_refresh_and_writes_nothing(client, base):
    at = page(client)
    assert "No roadmap yet" in all_text(at) and "Refresh" in all_text(at)
    assert not target(base).exists()


def test_refresh_and_snapshot_are_icon_buttons_with_names_on_hover(client):
    at = page(client)
    buttons = [at.button(key="roadmap_refresh"), at.button(key="roadmap_snapshot")]
    assert [(b.label, b.help) for b in buttons] == [
        ("\U0001F504", "Rebuild this repo's roadmap (writes openspec/roadmap.graph.yaml)"), ("\U0001F4F7", "Snapshot")]


def test_reloading_the_repo_list_shows_a_new_repo_and_keeps_the_picked_one(client, base):
    at = page(client)
    assert at.button(key="repo_reload").help == "Reload the list of repos registered with graph-store"
    (base / "added.txt").write_text("aaa")  # registered after the page was opened, and listed first
    at = at.button(key="repo_reload").click().run()  # at once: the engine's short cache is skipped
    picker = at.selectbox(key="roadmap_repo")
    assert picker.options == ["aaa", "demo", "nocode"] and picker.value == "demo"


def test_a_picked_repo_that_is_no_longer_registered_is_dropped(client, base):
    (base / "added.txt").write_text("aaa")
    at = page(client, "aaa")
    (base / "added.txt").unlink()
    at = at.button(key="repo_reload").click().run()
    assert not at.exception and at.selectbox(key="roadmap_repo").value in ("demo", "nocode")


def test_refresh_shows_the_roadmap_and_its_update_time(client, base):
    at = refresh(page(client))
    assert target(base).exists() and str(target(base)) in all_text(at)
    assert any(c.value.startswith("Updated ") for c in at.main.caption)


def test_a_failure_is_shown_and_the_previous_roadmap_stays(client, base):
    at = refresh(page(client))
    (base / "demo" / "openspec" / "milestones.yaml").write_text("milestones: [{id: a}, {id: a}]\n")
    at = refresh(at)
    assert "repeated milestone id" in all_text(at) and "Updated" in all_text(at)


# --- content

def test_milestones_show_progress_states_and_remaining_work(client, base):
    (base / "demo" / "openspec" / "milestones.yaml").write_text(stub.PLAN)
    at = refresh(page(client))
    text = all_text(at)
    assert [s.value for s in at.main.subheader][:2] == ["mvp-1", "mvp-2"]
    assert "Say hello" in text and "Must: 0 of 1 done" in text and "Remaining must: 1 S" in text
    assert "Remaining optional: 1 unsized" in text
    found = {r["Item"]: r for r in rows(at) if "Item" in r}
    assert (found["add-x"]["Priority"], found["add-x"]["State"], found["add-x"]["Tasks"], found["add-x"]["Size"]) == (
        "must", "ready to archive (not done)", "1/1", "S")
    assert found["add-y"]["State"] == "planned" and found["add-z"]["Priority"] == "optional"


def test_unassigned_work_is_shown_without_a_plan(client, base):
    at = refresh(page(client))
    assert "openspec/milestones.yaml" in all_text(at)
    assert [r["Item"] for r in rows(at)] == ["add-x"]


# --- browsing specs and changes

def links(block) -> list:
    """The page links of a part of the page, as protos (AppTest cannot click them)."""
    return [e.proto for e in block.get("page_link")]


def follow(at, link) -> AppTest:
    at.query_params.clear()
    at.query_params.update(parse_qs(link.query_string))
    at.run()
    assert not at.exception, at.exception
    return at


def view(at, name) -> AppTest:
    return at.selectbox(key="roadmap_view").set_value(name).run()


def entry(at, name) -> AppTest:
    return follow(at, next(p for p in links(at.main) if parse_qs(p.query_string)["item"] == [name]))


def test_the_controls_are_in_the_sidebar(client):
    at = page(client)
    assert [s.value for s in at.sidebar.subheader] == ["OpenSpec Console"] and not at.title
    picker = at.sidebar.selectbox(key="roadmap_view")
    assert picker.options == ["Milestones", "Specs", "Changes"] and picker.value == "milestones" and not links(at.sidebar)
    at = view(refresh(at), "specs")
    assert at.query_params["view"] == "specs" and at.query_params["item"] == "greeting"  # its first entry


def test_a_change_shows_its_documents_in_tabs(client, base):
    changes = base / "demo" / "openspec" / "changes"
    (changes / "add-x" / "proposal.md").write_text("Because greetings matter.")
    (base / "demo" / "openspec" / "milestones.yaml").write_text(stub.PLAN)
    at = view(refresh(page(client)), "changes")
    assert [p.label for p in links(at.main)] == ["\U0001F4E6 :primary[**add-x**]", "\U0001F5D3\ufe0f add-y", "\U0001F5D3\ufe0f add-z"]
    assert [t.label for t in at.tabs] == ["proposal", "design", "tasks", "specs/greeting"]
    assert "Because greetings matter." in all_text(at) and "Not written yet." in all_text(at)
    at = entry(at, "add-y")
    assert at.query_params["item"] == "add-y" and at.query_params["repo"] == "demo"
    assert "has not been created yet" in all_text(at) and not at.tabs


def test_a_spec_shows_its_text(client, base):
    spec = base / "demo" / "openspec" / "specs" / "audit"
    spec.mkdir(parents=True)
    (spec / "spec.md").write_text("Every decision is recorded.")
    at = view(refresh(page(client)), "specs")
    assert [p.label for p in links(at.main)] == ["\u2705 :primary[**audit**]", "\U0001F4DD greeting"]
    assert "Every decision is recorded." in all_text(at)
    at = entry(at, "greeting")
    assert [t.label for t in at.tabs] == ["delta from add-x"] and "ADDED Requirements" in all_text(at)


def test_a_bookmarked_link_opens_the_same_entry(client, base):
    refresh(page(client))
    at = AppTest.from_file(APP, default_timeout=30)
    at.session_state["_client"] = client
    at.query_params.update({"repo": "demo", "view": "specs", "item": "greeting"})
    at.run()
    assert not at.exception, at.exception
    assert at.selectbox(key="roadmap_repo").value == "demo"
    assert "greeting" in [s.value for s in at.main.subheader]


# --- snapshots

def test_snapshot_says_where_it_was_saved(client, base):
    at = snapshot(page(client), "mvp-1")
    copy = base / "demo" / "openspec" / "roadmaps" / f"{date.today().isoformat()}-mvp-1.graph.yaml"
    assert copy.is_file() and str(copy) in " ".join(s.value for s in at.success) and "Updated" in all_text(at)


@pytest.mark.parametrize("name, reason", [("", "Enter a snapshot name"), ("Bad Name", "kebab-case")])
def test_a_refused_snapshot_shows_the_reason(client, base, name, reason):
    at = snapshot(page(client), name)
    assert reason in " ".join(e.value for e in at.error) and not at.success
    assert not (base / "demo" / "openspec" / "roadmaps").exists()


# --- the chat

def chat_page(world, repo="demo") -> AppTest:
    return page(ApiClient("http://engine.test", http=world.http), repo)


def chat_text(at) -> str:
    """Everything written in the sidebar, chat messages included."""
    kinds = ("markdown", "caption", "error", "info", "warning", "code")
    return " | ".join(str(e.value) for kind in kinds for e in getattr(at.sidebar, kind))


@pytest.fixture
def make(tmp_path):
    worlds = []

    def build(*turns):
        worlds.append(h.World(tmp_path, turns))
        return worlds[-1]

    yield build
    for w in worlds:
        w.stop()


def finish(world, at, **params) -> AppTest:
    world.wait(**params)
    return at.run()


def test_send_shows_the_reply_and_actions(make):
    w = make([h.say("It prints **hi**."), h.AgentEvent(h.EventKind.TOOL_CALL, {"tool": "Bash", "input": {"command": "ls `x`"}})])
    at = chat_page(w)
    assert "No change selected** · phase: explore" in chat_text(at)
    at.chat_input(key="chat_input_demo").set_value("What is here?").run()
    at = finish(w, at)
    text = chat_text(at)
    assert "What is here?" in text and "It prints **hi**." in text and "`Bash: ls 'x'`" in text and "Done in" in text
    assert not at.chat_input(key="chat_input_demo").disabled and at.button(key="chat_stop").disabled


def test_the_chat_is_about_the_picked_change_and_the_view_follows_the_turn(make):
    w = make()
    tasks = w.base / "demo" / "openspec" / "changes" / "add-x" / "tasks.md"
    tasks.write_text("- [ ] one\n")
    w.agent.turns = [[lambda cwd: tasks.write_text("- [x] one\n")]]
    at = view(refresh(chat_page(w)), "changes")
    assert "**add-x** · phase: design" in chat_text(at)
    assert "tasks 0/1" in all_text(at)
    at.chat_input[0].set_value("do it").run()
    at = finish(w, at, change="add-x")
    assert "tasks 1/1" in all_text(at) and "**add-x** · phase: archive" in chat_text(at)
    assert w.agent.calls[0].prompt.startswith("do it\n\n[Console: the selected change is `add-x`")


@pytest.mark.parametrize("button, allowed", [("once", True), ("session", True), ("deny", False)])
def test_a_permission_request_is_answered(make, button, allowed):
    command = "python3 -c 'print(1)'  # a long command shown in full " + "x" * 150
    w = make([("ask", "Bash", {"command": command})])
    at = chat_page(w)
    at.chat_input[0].set_value("go").run()
    item = w.waiting()
    at.run()
    assert [c.value for c in at.sidebar.code] == [command] and at.chat_input[0].disabled and not at.button(key="chat_stop").disabled
    at.button(key=f"chat_{button}_{item['id']}").click().run()
    at = finish(w, at)
    assert [r.allow for r in w.agent.replies] == [allowed] and not at.sidebar.code


def test_a_question_is_answered_with_a_choice_or_own_words(make):
    inp = {"questions": [{"question": "Which store?", "options": [{"label": "SQLite"}, {"label": "Files"}]}]}
    w = make([("ask", "AskUserQuestion", inp)], [("ask", "AskUserQuestion", inp)])
    at = chat_page(w)
    for expected, fill in (("Files", lambda i: at.radio(key=f"chat_q_{i}_0").set_value("Files")),
                           ("YAML", lambda i: at.text_input(key=f"chat_q_{i}_0_other").input("YAML"))):
        at.chat_input[0].set_value("go").run()
        item = w.waiting()
        at.run()
        at.button(key=f"chat_answer_{item['id']}").click().run()
        assert "Answer every question" in chat_text(at)
        fill(item["id"])
        at.button(key=f"chat_answer_{item['id']}").click().run()
        at = finish(w, at)
        assert w.agent.replies[-1].updated_input["answers"] == {"Which store?": expected}


def test_stop_and_new_conversation(make):
    w = make([("ask", "Bash", {"command": "slow"})])
    at = chat_page(w)
    at.chat_input[0].set_value("go").run()
    w.waiting()
    at.run()
    at.button(key="chat_stop").click().run()
    at = finish(w, at)
    assert "Stopped in" in chat_text(at)
    at.button(key="chat_new").click().run()
    assert "go" not in [m.value for m in at.sidebar.markdown] and at.button(key="chat_new").disabled


def test_without_code_the_chat_is_off_and_browsing_works(make):
    w = make()
    (w.base / "nocode" / "openspec").mkdir(parents=True)
    at = refresh(chat_page(w, "nocode"))
    assert at.chat_input(key="chat_input_nocode").disabled and "graph-store register" in chat_text(at)
    assert "Unassigned changes" in [s.value for s in at.main.subheader]


def test_each_repo_has_its_own_conversation(make):
    w = make([h.say("about demo")])
    (w.base / "nocode" / "openspec").mkdir(parents=True)
    at = chat_page(w)
    at.chat_input[0].set_value("hi").run()
    at = finish(w, at)
    at.selectbox(key="roadmap_repo").set_value("nocode").run()
    assert "about demo" not in chat_text(at)
    at.selectbox(key="roadmap_repo").set_value("demo").run()
    assert "about demo" in chat_text(at)


def test_an_engine_that_cannot_be_reached(make):
    at = page(ApiClient("http://127.0.0.1:1"), repo=None)
    assert "Engine unreachable" in " ".join(e.value for e in at.error)


def test_apply_button_sends_the_skill_for_the_picked_change(make):
    w = make()
    (w.base / "demo" / "openspec" / "changes" / "add-x" / "tasks.md").write_text("- [ ] one\n")
    at = chat_page(w)
    assert at.button(key="act_apply").disabled and "Changes view" in at.button(key="act_apply").help
    at = view(refresh(at), "changes")
    assert at.button(key="act_apply").help == "/openspec-apply-change add-x (store `demo`)"
    at.button(key="act_apply").click().run()
    at = finish(w, at, change="add-x")
    assert w.agent.calls[0].prompt.startswith("/openspec-apply-change add-x (store `demo`)\n\n[Console:")
    assert "phase: build" in chat_text(at)


def test_save_exploration_after_a_conversation(make):
    w = make()
    at = chat_page(w)
    at.button(key="act_explore").click().run()
    at = finish(w, at)
    at.text_input(key="act_name_demo_None").input("add-idea")
    at.button(key="act_save").click().run()
    finish(w, at)
    assert "`explore.md`" in w.agent.calls[1].prompt and "`add-idea`" in w.agent.calls[1].prompt


def test_buttons_are_off_without_the_code(make):
    w = make()
    (w.base / "nocode" / "openspec").mkdir(parents=True)
    at = chat_page(w, "nocode")
    assert all(at.button(key=f"act_{a}").disabled for a in ("explore", "design", "apply", "archive"))


def test_the_accept_all_toggle(make):
    w = make([("ask", "Bash", {"command": "touch thing"})])
    at = chat_page(w)
    toggle = at.toggle(key="chat_accept_all_demo")
    assert toggle.label == "Accept All" and not toggle.value and "nothing is undone" in toggle.help
    at.chat_input[0].set_value("go").run()
    w.waiting()
    at.run()
    assert not at.toggle(key="chat_accept_all_demo").disabled  # while the request is waiting
    at.toggle(key="chat_accept_all_demo").set_value(True).run()
    at = finish(w, at)
    assert [r.allow for r in w.agent.replies] == [True] and not at.sidebar.code
    assert "Accept All is on" in chat_text(at) and "Accepted automatically: Bash: touch thing" in chat_text(at)
    at.toggle(key="chat_accept_all_demo").set_value(False).run()
    assert "Accept All is on" not in chat_text(at) and w.view()["accept_all"] is False


def test_a_destructive_request_says_why_it_waits(make):
    w = make([("ask", "Bash", {"command": "rm thing"})])
    at = chat_page(w)
    at.toggle(key="chat_accept_all_demo").set_value(True).run()
    at.chat_input[0].set_value("go").run()
    item = w.waiting()
    at.run()
    assert "Looks destructive (`rm`)" in chat_text(at) and not w.agent.replies
    at.button(key=f"chat_deny_{item['id']}").click().run()
    finish(w, at)
    assert [r.allow for r in w.agent.replies] == [False]



def test_each_turn_offers_its_reply_to_copy():
    from openspec_ui.ui.chat_panel import replies

    def events(*kinds):
        return [{"seq": n, "kind": k, "data": {"text": f"t{n}"}} for n, k in enumerate(kinds)]

    two = events("user", "message", "tool_call", "message", "finished", "user", "message")
    assert replies(two, running=True) == {4: "t1\n\nt3"}  # nothing yet for the turn still running
    assert replies(two, running=False) == {4: "t1\n\nt3", 6: "t6"}
    assert replies(events("user", "message", "user", "finished"), running=False) == {1: "t1"}  # cut off, then silent
    assert replies(events("user", "tool_call", "finished"), running=False) == {}
