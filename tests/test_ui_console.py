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
    settings = replace(settings_for(tmp_path), store_command=stub.graph_store(base))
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
    assert [t.label for t in at.text_input] == ["Change to save into", "Snapshot name"]  # no box for a path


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
    assert picker.options == ["Milestones", "Specs", "Changes", "Decisions"] and picker.value == "milestones" and not links(at.sidebar)
    at = view(refresh(at), "specs")
    assert at.query_params["view"] == "specs" and at.query_params["item"] == "greeting"  # its first entry


def test_a_change_shows_its_documents_in_tabs(client, base):
    changes = base / "demo" / "openspec" / "changes"
    (changes / "add-x" / "proposal.md").write_text("Because greetings matter.")
    (base / "demo" / "openspec" / "milestones.yaml").write_text(stub.PLAN)
    at = view(refresh(page(client)), "changes")
    assert [p.label for p in links(at.main)] == ["\U0001F4E6 :primary[**add-x**] (1/1)", "\U0001F5D3\ufe0f add-y", "\U0001F5D3\ufe0f add-z"]
    assert [t.label for t in at.tabs] == ["proposal", "design", "tasks", "specs/greeting"]
    assert "Because greetings matter." in all_text(at) and "Not written yet." in all_text(at)
    at = entry(at, "add-y")
    assert at.query_params["item"] == "add-y" and at.query_params["repo"] == "demo"
    assert "has not been created yet" in all_text(at) and not at.tabs


def test_exploration_notes_are_the_first_tab_and_open_until_there_are_tasks(client, base, monkeypatch):
    import streamlit as st

    opened, tabs = [], st.tabs
    monkeypatch.setattr(st, "tabs", lambda labels, **kw: opened.append(kw["default"]) or tabs(labels, **kw))
    changes = base / "demo" / "openspec" / "changes"
    (changes / "add-x" / "explore.md").write_text("What we thought.")
    (changes / "idea").mkdir()
    (changes / "idea" / "explore.md").write_text("Only an idea.")
    at = entry(view(refresh(page(client)), "changes"), "add-x")
    assert [t.label for t in at.tabs] == ["explore", "proposal", "design", "tasks", "specs/greeting"]
    assert opened[-1] == "tasks"
    at = entry(at, "idea")
    assert [t.label for t in at.tabs] == ["explore", "proposal", "design", "tasks"]
    assert opened[-1] == "explore" and "Only an idea." in all_text(at)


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


# --- applying several changes

def with_open_changes(w, *names):
    for name in names:
        folder = w.base / "demo" / "openspec" / "changes" / name
        folder.mkdir(parents=True)
        (folder / "tasks.md").write_text("- [ ] one\n")


def ticked_page(w, *names):
    with_open_changes(w, "add-a", "add-b")
    at = view(refresh(chat_page(w)), "changes")
    for name in names:
        at.checkbox(key=f"batch_tick_{name}").check()
    return at.run() if names else at


def queue_done(view):
    return not view["running"] and view["queue"] and not view["queue"]["active"]


def test_in_progress_and_ready_to_archive_changes_have_a_checkbox(make):
    at = ticked_page(make())
    assert sorted(c.key for c in at.checkbox if c.key.startswith("batch_tick_")) == ["batch_tick_add-a", "batch_tick_add-b", "batch_tick_add-x"]
    labels = {c.key: c.label for c in at.checkbox}
    assert labels["batch_tick_add-a"] == "Apply add-a together with the other ticked changes"
    assert labels["batch_tick_add-x"] == "Archive add-x together with the other ticked changes"


def test_apply_with_nothing_or_one_change_ticked_acts_on_the_picked_change(make):
    w = make()
    at = ticked_page(w, "add-b")
    assert at.button(key="act_apply").help == "/openspec-apply-change add-a (store `demo`)"
    assert "wait at each permission" not in chat_text(at)
    at.button(key="act_apply").click().run()
    finish(w, at, change="add-a")
    assert [c.prompt.split("\n")[0] for c in w.agent.calls] == ["/openspec-apply-change add-a (store `demo`)"]
    assert w.view()["queue"] is None


def test_apply_with_several_ticked_runs_them_in_list_order_and_shows_progress(make):
    w = make([("ask", "Bash", {"command": "slow"})], [])
    at = ticked_page(w, "add-b", "add-a")  # ticked in the other order
    button = at.button(key="act_apply")
    assert not button.disabled and "2 changes" in button.help and "add-a, add-b" in button.help
    assert "Accept All is off, so the queue will wait at each permission request and question." in chat_text(at)
    button.click().run()
    w.waiting()
    at = at.run()
    text = chat_text(at)
    assert "Applying 1 of 2:** add-a" in text and "add-a: running | add-b: waiting" in text
    assert at.button(key="act_apply").disabled and not at.button(key="chat_stop").disabled
    w.post("answer", id=w.view()["pending"][0]["id"], decision="once")
    w.wait(queue_done)
    text = chat_text(at.run())
    assert "Apply of 2 changes ended." in text and "add-a: done | add-b: done" in text
    assert [c.prompt.split("\n")[0] for c in w.agent.calls] == [f"/openspec-apply-change add-{n} (store `demo`)" for n in "ab"]


def test_the_batch_warning_is_gone_with_accept_all_and_a_stopped_queue_says_where(make):
    w = make([("ask", "Bash", {"command": "slow"})], [])
    at = ticked_page(w, "add-a", "add-b")
    at.toggle(key="chat_accept_all_demo").set_value(True).run()
    assert "wait at each permission" not in chat_text(at)
    at.toggle(key="chat_accept_all_demo").set_value(False).run()
    at.button(key="act_apply").click().run()
    w.waiting()
    at.run().button(key="chat_stop").click().run()
    w.wait(queue_done)
    text = chat_text(at.run())
    assert "ended." in text and "add-a: stopped | add-b: not run" in text


def test_a_skipped_change_is_shown_with_its_reason(make):
    w = make([("ask", "Bash", {"command": "slow"})])
    at = ticked_page(w, "add-a", "add-b")
    (w.base / "demo" / "openspec" / "changes" / "add-a" / "tasks.md").write_text("Start after `add-z` is done.\n\n- [ ] one\n")
    at.button(key="act_apply").click().run()
    w.waiting()
    text = chat_text(at.run())
    reason = "Skipped add-a: `add-z` is neither an active nor an archived change"
    assert "Applying 2 of 2:** add-b" in text and "add-a: skipped | add-b: running" in text and reason in text
    w.post("answer", id=w.view()["pending"][0]["id"], decision="once")
    w.wait(queue_done)
    text = chat_text(at.run())
    assert "Apply of 2 changes ended." in text and "add-a: skipped | add-b: done" in text and reason in text


def complete_changes(w, *names):
    for name in names:
        folder = w.base / "demo" / "openspec" / "changes" / name
        folder.mkdir(parents=True)
        (folder / "tasks.md").write_text("- [x] one\n")


def archive_page(w, *names):
    """The Changes list with add-a and add-b in progress and add-x, add-y and add-z ready to archive; `names` ticked."""
    with_open_changes(w, "add-a", "add-b")
    complete_changes(w, "add-y", "add-z")
    at = view(refresh(chat_page(w)), "changes")
    for name in names:
        at.checkbox(key=f"batch_tick_{name}").check()
    return at.run() if names else at


def test_archive_with_several_ticked_archives_them_in_list_order_and_shows_progress(make):
    w = make([("ask", "Bash", {"command": "slow"})], [])
    at = archive_page(w, "add-y", "add-x")
    button = at.button(key="act_archive")
    assert not button.disabled and "2 changes" in button.help and "add-x, add-y" in button.help
    assert "Accept All is off, so the queue will wait at each permission request and question." in chat_text(at)
    button.click().run()
    w.waiting()
    text = chat_text(at.run())
    assert "Archiving 1 of 2:** add-x" in text and "add-x: running | add-y: waiting" in text
    w.post("answer", id=w.view()["pending"][0]["id"], decision="once")
    w.wait(queue_done)
    text = chat_text(at.run())
    assert "Archive of 2 changes ended." in text and "add-x: done | add-y: done" in text
    assert [c.prompt.split("\n")[0] for c in w.agent.calls] == [f"/openspec-archive-change add-{n} (store `demo`)" for n in "xy"]


def test_each_button_acts_on_its_own_kind_and_names_the_others_as_skipped(make):
    w = make([], [])
    at = archive_page(w, "add-a", "add-b", "add-x")
    assert "Apply 2 changes" in at.button(key="act_apply").help and "Skipped, not in progress: add-x" in at.button(key="act_apply").help
    assert "Archive 1 change one after" in at.button(key="act_archive").help and "Skipped, not ready to archive: add-a, add-b" in at.button(key="act_archive").help
    at.button(key="act_archive").click().run()  # one match is a queue of one, not the picked change
    queue = w.wait(queue_done)["queue"]
    assert queue["action"] == "archive" and [(i["change"], i["state"]) for i in queue["items"]] == [
        ("add-x", "done"), ("add-a", "skipped"), ("add-b", "skipped")]
    assert [c.prompt.split("\n")[0] for c in w.agent.calls] == ["/openspec-archive-change add-x (store `demo`)"]
    text = chat_text(at.run())
    assert "Archive of 1 changes ended." in text and "Skipped add-a: in progress, not ready to archive" in text


def test_a_button_with_no_matching_ticked_change_is_disabled_and_says_so(make):
    at = archive_page(make(), "add-a", "add-b")
    assert at.button(key="act_archive").disabled and at.button(key="act_archive").help == "None of the ticked changes is ready to archive"
    assert not at.button(key="act_apply").disabled


def test_archive_with_one_change_ticked_still_acts_on_the_picked_change(make):
    at = archive_page(make(), "add-y")
    assert at.button(key="act_archive").help == "/openspec-archive-change add-a (store `demo`)"
    assert "wait at each permission" not in chat_text(at)


def test_the_client_starts_an_archive_batch(make):
    w = make([], [])
    complete_changes(w, "add-y")
    api = ApiClient("http://engine.test", http=w.http)
    api.refresh_roadmap("demo")
    assert api.chat_batch("demo", ["add-x", "add-y"], action="archive")["queue"]["action"] == "archive"
    assert [i["change"] for i in w.wait(queue_done)["queue"]["items"]] == ["add-x", "add-y"]


def test_the_client_starts_a_batch(make):
    w = make([], [])
    with_open_changes(w, "add-a", "add-b")
    api = ApiClient("http://engine.test", http=w.http)
    api.refresh_roadmap("demo")
    assert api.chat_batch("demo", ["add-a", "add-b"])["started"]
    assert [i["change"] for i in w.wait(queue_done)["queue"]["items"]] == ["add-a", "add-b"]


def test_changes_are_grouped_by_state_and_sorted_within_each_group(make):
    w = make()
    with_open_changes(w, "add-10", "add-2", "add-b")
    archive = w.base / "demo" / "openspec" / "changes" / "archive"
    for name in ("2026-01-01-zeta", "2026-01-01-alpha"):
        (archive / name).mkdir(parents=True)
    at = view(refresh(chat_page(w)), "changes")
    names = [parse_qs(p.query_string)["item"][0] for p in links(at.main)]
    assert names[:3] == ["add-2", "add-10", "add-b"] and names[3] == "add-x"  # in progress, then ready to archive
    assert names[4:] == sorted(names[4:]) and all(n.endswith(("alpha", "zeta")) for n in names[4:])  # archived last
    assert [c.key for c in at.checkbox if c.key.startswith("batch_tick_")] == [
        "batch_tick_add-2", "batch_tick_add-10", "batch_tick_add-b", "batch_tick_add-x"]  # no box for archived changes


# --- tabs: only new messages are fetched, and a change made elsewhere is shown

class Recording(ApiClient):
    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self.afters = []

    def chat(self, repo, change=None, after=-1):
        self.afters.append(after)
        return super().chat(repo, change, after)


def recording_page(world):
    client = Recording("http://engine.test", http=world.http)
    return page(client), client


def test_the_view_says_the_last_message_number(make):
    w = make([h.say("a")])
    assert w.view()["last_seq"] == -1
    w.send("hi")
    assert w.wait()["last_seq"] == 2 and w.view(after=1)["events"][0]["seq"] == 2


def test_only_new_messages_are_fetched_and_the_earlier_ones_stay(make):
    w = make([h.say("first reply")], [h.say("second reply")])
    at, client = recording_page(w)
    at.chat_input(key="chat_input_demo").set_value("one").run()
    at = finish(w, at)
    client.afters.clear()
    w.send("two")
    w.wait(lambda v: v["last_seq"] == 5)
    at.run()
    text = chat_text(at)
    assert "first reply" in text and "second reply" in text and "one" in text and "two" in text
    assert text.count("first reply") == 1 and client.afters and client.afters[0] == 2  # not the whole conversation again


def test_a_new_conversation_starts_empty(make):
    w = make([h.say("old reply")])
    at, client = recording_page(w)
    at.chat_input(key="chat_input_demo").set_value("old").run()
    at = finish(w, at)
    assert "old reply" in chat_text(at)
    w.post("new")  # from another tab
    at.run()
    text = chat_text(at)
    assert "old reply" not in text and "Ask about the repo" in text
    w.send("fresh")
    w.wait()
    at.run()
    assert "fresh" in chat_text(at) and "old reply" not in chat_text(at)


def watcher():
    """The page as a tab draws it, then something happens in another tab, then the transcript polls."""
    import streamlit as st

    from openspec_ui.ui import chat_panel as p

    client = st.session_state["_client"]
    st.session_state["runs"] = st.session_state.get("runs", 0) + 1
    st.session_state["chat_seen_demo"] = p.summary(p.chat_view(client, "demo", None))
    elsewhere = st.session_state.pop("elsewhere", None)
    if elsewhere:
        elsewhere()
    p.transcript(client, "demo", None)


def poll(world, elsewhere=None) -> int:
    """How many times the page was drawn after one poll, with `elsewhere` done between."""
    at = AppTest.from_function(watcher, default_timeout=30)
    at.session_state["_client"] = ApiClient("http://engine.test", http=world.http)
    at.session_state["elsewhere"] = elsewhere
    at.run()
    assert not at.exception, at.exception
    return at.session_state["runs"]


def test_a_poll_with_nothing_new_leaves_the_page_alone(make):
    w = make()
    assert poll(w) == 1


def test_accept_all_turned_on_elsewhere_redraws_the_page(make):
    w = make()
    assert poll(w, lambda: w.post("accept-all", on=True)) == 2


def test_a_turn_from_elsewhere_redraws_the_page(make):
    w = make([h.say("hi")])
    assert poll(w, lambda: w.send("go")) == 2


def test_a_turn_that_ended_elsewhere_redraws_the_page(make):
    w = make([h.say("hi")])

    def turn():
        w.send("go")
        w.wait()

    assert poll(w, turn) == 2


def test_a_new_conversation_from_elsewhere_redraws_the_page(make):
    w = make([h.say("hi")])
    w.send("go")
    w.wait()
    assert poll(w, lambda: w.post("new")) == 2


def test_a_running_turn_does_not_redraw_the_page_for_each_message():
    seen = {"session": "s", "last_seq": 1, "running": True, "accept_all": False, "pending": []}
    from openspec_ui.ui.chat_panel import changed

    assert not changed(seen, {**seen, "last_seq": 5, "pending": ["a"]})
    assert changed(seen, {**seen, "accept_all": True}) and changed(seen, {**seen, "running": False})
    idle = {**seen, "running": False}
    assert changed(idle, {**idle, "last_seq": 5}) and changed(idle, {**idle, "pending": ["a"]})


def test_a_page_newer_than_its_engine_still_draws(make, monkeypatch):
    from openspec_ui.ui.chat_panel import changed, summary

    real = ApiClient.chat
    monkeypatch.setattr(ApiClient, "chat", lambda *a, **k: {key: v for key, v in real(*a, **k).items() if key != "last_seq"})
    at = chat_page(make([]))
    assert not at.exception and "older than this page" in chat_text(at)
    assert at.text_input(key="roadmap_snapshot_name") and at.chat_input  # everything below the chat is still there
    view = {"session": "s", "running": False, "pending": []}
    assert not changed(summary(view), summary(view))


def test_saving_an_exploration_without_a_name_warns(make):
    w = make()
    at = chat_page(w)
    at.button(key="act_explore").click().run()
    at = finish(w, at)
    at.button(key="act_save").click().run()
    assert not at.exception and "name the change to save into" in chat_text(at)
    assert len(w.agent.calls) == 1  # nothing was sent


def test_a_reloaded_client_raises_the_error_the_pages_catch():
    import importlib.util

    from openspec_ui.ui import client as loaded

    spec = importlib.util.spec_from_file_location("client_reloaded", loaded.__file__)
    again = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(again)
    assert again.ApiClient is not loaded.ApiClient and again.ApiError is loaded.ApiError


def test_a_client_kept_from_before_an_edit_is_replaced(monkeypatch):
    import streamlit as st

    from openspec_ui.ui import shared

    class Old:  # what a session still holds after client.py changed under it
        base_url, _http = "http://engine.test", object()

    state = {"_client": Old()}
    monkeypatch.setattr(st, "session_state", state)
    got = shared.get_client()
    assert type(got) is ApiClient and got.base_url == "http://engine.test" and got._http is Old._http
    assert shared.get_client() is got


# --- a store, then a repo (select-store-then-repo)

@pytest.fixture
def two(tmp_path, base):
    """`demo` held by checkout `stores` and `zinet` by `co2`; the engine reads both."""
    (base / "co2").mkdir()
    (base / "co2.on").write_text("1")
    stub.make_store(base, "zinet")
    (base / "zcode").mkdir()
    settings = replace(settings_for(tmp_path), store_command=stub.graph_store(base), store_dirs=(base, base / "co2"))
    db = make_engine(settings)
    SQLModel.metadata.create_all(db)
    with TestClient(create_app(SqlRepository(db), settings)) as http:
        yield ApiClient("http://engine.test", http=http)


def store_page(client, **query) -> AppTest:
    at = AppTest.from_file(APP, default_timeout=30)
    at.session_state["_client"] = client
    for k, v in query.items():
        at.query_params[k] = v
    at.run()
    assert not at.exception, at.exception
    return at


def test_two_stores_offer_a_store_then_only_its_repos(two, base):
    at = store_page(two)
    store = at.selectbox(key="roadmap_store")
    assert store.options == ["stores", "co2"]  # the folder names
    assert at.selectbox(key="roadmap_repo").options == ["demo"]
    store.set_value(str(base / "co2")).run()
    assert at.selectbox(key="roadmap_repo").value == "zinet"  # a new store selects its first repo
    assert at.selectbox(key="roadmap_repo").options == ["zinet"]
    refresh(at)  # the address names the store once there is something to show
    assert at.query_params["store"] == "co2" and at.query_params["repo"] == "zinet"


def test_one_store_shows_no_store_dropdown(client):
    at = page(client)
    assert "roadmap_store" not in [s.key for s in at.selectbox]
    assert "store" not in at.query_params


def test_a_link_from_before_stores_finds_the_repos_own_store(two, base):
    at = store_page(two, repo="zinet", view="milestones")
    assert at.selectbox(key="roadmap_store").value == str(base / "co2")
    assert at.selectbox(key="roadmap_repo").value == "zinet"


def test_a_link_naming_the_wrong_store_shows_the_repo_in_its_own(two, base):
    at = store_page(two, store="stores", repo="zinet", view="milestones")
    assert at.selectbox(key="roadmap_repo").value == "zinet" and at.selectbox(key="roadmap_store").value == str(base / "co2")
    assert "does not hold `zinet`" in all_text(at)


def test_a_link_with_all_four_parts_opens_that_entry(two, base):
    at = store_page(two, store="co2", repo="zinet", view="changes", item="add-x")
    refresh(at)
    assert at.selectbox(key="roadmap_store").value == str(base / "co2")
    assert at.query_params["store"] == "co2" and at.query_params["item"] == "add-x"


def test_page_texts_name_the_configured_store_tool(tmp_path, base):
    renamed = base / "openspec-store"
    renamed.write_text(open(stub.graph_store(base)).read())
    renamed.chmod(0o755)
    settings = replace(settings_for(tmp_path), store_command=str(renamed))
    db = make_engine(settings)
    SQLModel.metadata.create_all(db)
    with TestClient(create_app(SqlRepository(db), settings)) as http:
        at = store_page(ApiClient("http://engine.test", http=http), repo="ghost")
    assert "`openspec-store register <folder>`" in all_text(at)


def test_the_sync_now_toggle(make):
    w = make()
    at = chat_page(w)
    toggle = at.toggle(key="chat_sync_now_demo")
    assert toggle.label == "Sync Now" and not toggle.value and "Accept All's" in toggle.help
    assert at.toggle(key="chat_accept_all_demo").label == "Accept All"
    toggle.set_value(True).run()
    assert w.view()["sync_now"] is True and w.view()["accept_all"] is False
    assert at.toggle(key="chat_sync_now_demo").value
    at.toggle(key="chat_sync_now_demo").set_value(False).run()
    assert w.view()["sync_now"] is False
