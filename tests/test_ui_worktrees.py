"""The Console page for a repo cloned from a URL: a conversation per change, warnings, work elsewhere, and removing a worktree."""
import pytest

import chat_helpers as h
import git_repos as g
from clone_world import ASK, CloneWorld
from test_ui_console import chat_page, chat_text, entry, links, poll, view


@pytest.fixture
def make(tmp_path):
    worlds = []

    def build(*turns, **kw):
        worlds.append(CloneWorld(tmp_path, turns, **kw))
        return worlds[-1]

    yield build
    for w in worlds:
        w.stop()


def side_links(at):
    return [p.label for p in links(at.sidebar)]


def main_text(at):
    return " | ".join(str(e.value) for kind in ("markdown", "warning", "caption", "error", "code") for e in getattr(at.main, kind))


def test_each_change_shows_its_own_conversation_branch_and_warnings(make):
    w = make([h.say("about a")])
    w.change("add-a", spec="agent-console")
    w.change("add-b", spec="agent-console")
    w.refresh()
    at = entry(view(chat_page(w), "changes"), "add-a")
    assert "branch `openspec/add-a`" in chat_text(at) and "`add-b` also modifies the spec `agent-console`" in chat_text(at)
    assert not at.button(key="act_apply").disabled  # a warning stops nothing
    at.chat_input[0].set_value("go").run()
    w.finish("add-a")
    at.run()
    assert "about a" in chat_text(at)
    at = entry(at, "add-b")
    assert "about a" not in chat_text(at) and "branch `openspec/add-b`" in chat_text(at)
    at = view(at, "milestones")
    assert "about a" not in chat_text(at) and "branch" not in chat_text(at)
    at = entry(view(at, "changes"), "add-a")
    assert "about a" in chat_text(at)


def test_an_own_folder_shows_one_conversation_and_no_branch(tmp_path):
    w = h.World(tmp_path, [[h.say("the one")]])
    try:
        (w.base / "demo" / "openspec" / "changes" / "add-y").mkdir()
        (w.base / "demo" / "openspec" / "changes" / "add-y" / "tasks.md").write_text("- [ ] one\n")
        w.http.post("/roadmap/refresh", json={"repo": "demo"})
        at = entry(view(chat_page(w), "changes"), "add-x")
        at.chat_input[0].set_value("go").run()
        w.wait()
        at = entry(at, "add-y")
        assert "the one" in chat_text(at) and "branch" not in chat_text(at) and not side_links(at)
    finally:
        w.stop()


def test_work_elsewhere_is_linked_and_its_request_can_be_answered_there(make):
    w = make([ASK], [h.say("b")])
    at = entry(view(chat_page(w), "changes"), "add-b")
    assert not side_links(at)
    w.send("go", change="add-a")
    item = w.pending("add-a")
    at.run()
    assert side_links(at) == ["**add-a** waits for your answer"]
    assert f"chat_once_{item['id']}" not in [b.key for b in at.button] and not at.chat_input[0].disabled
    at = entry(at, "add-a")
    at.button(key=f"chat_once_{item['id']}").click().run()
    w.finish("add-a")
    assert not side_links(entry(at, "add-b"))


def test_a_request_elsewhere_redraws_an_idle_page_and_nothing_else_does(make, monkeypatch):
    from openspec_ui.ui import chat_panel

    w = make([ASK])
    assert poll(w) == 1

    def ask_elsewhere():
        w.send("go", change="add-a")
        w.pending("add-a")

    assert poll(w, ask_elsewhere) == 2
    assert poll(w) == 1  # it still waits: nothing changed
    seen = chat_panel.summary(w.view(change="add-b"))
    assert not chat_panel.changed(seen, chat_panel.summary(w.view(change="add-b")))
    assert chat_panel.changed({**seen, "running": True}, {**seen, "running": True, "others": []})


def test_stop_and_accept_all_act_on_the_shown_change(make):
    w = make([ASK], [ASK])
    for change in ("add-a", "add-b"):
        w.send("go", change=change)
        w.pending(change)
    at = entry(view(chat_page(w), "changes"), "add-a")
    at.button(key="chat_stop").click().run()
    w.finish("add-a")
    assert w.view(change="add-b")["running"]
    at.run()
    at.toggle(key="chat_accept_all_demo").set_value(True).run()
    assert w.view(change="add-a")["accept_all"] and w.view(change="add-b")["pending"]
    at.button(key="chat_new").click().run()
    assert w.view(change="add-a")["events"] == [] and w.view(change="add-b")["events"]


def test_a_merged_archived_changes_worktree_is_removed_after_a_yes(make, monkeypatch):
    w = make([lambda cwd: g.commit(cwd, "a.py"), lambda cwd: (cwd / ".env").write_text("")])
    w.send("go", change="add-a")
    w.finish("add-a")
    g.fake_gh(w.tmp / "bin", monkeypatch, [g.git(w.tree("add-a"), "rev-parse", "HEAD")])
    check, yes, no = (f"worktree_demo_add-a_{k}" for k in ("check", "yes", "no"))
    at = entry(view(chat_page(w), "changes"), "add-a")
    assert check not in [b.key for b in at.button]  # not archived
    w.archive("add-a")
    at.run()
    at.button(key=check).click().run()
    assert "`.env`" in main_text(at) and w.tree("add-a").exists()
    at.button(key=no).click().run()
    assert w.tree("add-a").exists()
    at.button(key=check).click().run()
    at.button(key=yes).click().run()
    assert not at.exception and not w.tree("add-a").exists() and check not in [b.key for b in at.button]


def test_an_unmerged_worktree_shows_how_to_remove_it_by_hand(make, monkeypatch):
    w = make([])
    w.send("go", change="add-a")
    w.finish("add-a")
    g.fake_gh(w.tmp / "bin", monkeypatch)
    w.archive("add-a")
    at = entry(view(chat_page(w), "changes"), "add-a")
    at.button(key="worktree_demo_add-a_check").click().run()
    text = main_text(at)
    assert "no merged pull request" in text and "worktree remove" in text
    assert "worktree_demo_add-a_yes" not in [b.key for b in at.button]


def test_apply_of_another_change_stays_usable_while_one_runs(make):
    w = make([ASK], [ASK])
    w.change("add-a", spec="agent-console")
    w.change("add-b", spec="other")
    w.refresh()
    at = entry(view(chat_page(w), "changes"), "add-a")
    at.button(key="act_apply").click().run()
    w.pending("add-a")
    at = entry(at, "add-b")
    assert not at.button(key="act_apply").disabled
