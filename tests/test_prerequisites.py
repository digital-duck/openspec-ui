"""The "Start after" line of a change, the order it gives, and skipping a change whose prerequisite is not done."""
import pytest

from openspec_ui.prerequisites import blocked, ordered, prerequisites
from test_batch import applied, batch, done, make, states  # noqa: F401


def tasks(root, name, text, archived=False):
    folder = root / "openspec" / "changes" / ("archive/2026-01-02-" + name if archived else name)
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "tasks.md").write_text(text)


# --- reading the line

@pytest.mark.parametrize("text, names", [
    ("# Tasks\n\n- [ ] 1.1 `x`\n", []),
    ("# Tasks\n\nStart after `b` is done.\n", ["b"]),
    ("# Tasks\n\nStart after `b` and `c` are done.\n\nStart after `d`.\n", ["b", "c"]),  # the first line only
    ("Start after lunch.\n", []),
    ("Do not Start after `b`.\nStart afterwards `c`.\n", []),
])
def test_the_names_on_the_line(tmp_path, text, names):
    tasks(tmp_path, "a", text)
    assert prerequisites(tmp_path, "a") == names


def test_a_missing_file_means_none(tmp_path):
    assert prerequisites(tmp_path, "a") == []


# --- the order

@pytest.mark.parametrize("names, needs, expected", [
    ("abc", {}, "abc"),
    ("abc", {"a": ["b"]}, "bac"),
    ("acb", {"a": ["b"]}, "cba"),  # only the change that must wait moves
    ("abc", {"a": ["b"], "b": ["c"]}, "cba"),
    ("abc", {"a": ["z"]}, "abc"),  # not ticked: nothing to order
    ("abc", {"a": ["b"], "b": ["a"]}, "cab"),  # a circle: the rest first
    ("ab", {"a": ["a"]}, "ba"),
])
def test_ticked_prerequisites_come_first_and_list_order_holds_otherwise(names, needs, expected):
    assert "".join(ordered(list(names), needs)) == expected


# --- whether it can start

def test_a_prerequisite_without_tasks_or_with_a_path_for_a_name_is_not_done(tmp_path):
    tasks(tmp_path, "a", "Start after `b` and `../b`.\n- [ ] one\n")
    tasks(tmp_path, "b", "nothing yet\n")
    assert blocked(tmp_path, "a", ["a"]) == "`b` is not done (it has no tasks); `../b` is neither an active nor an archived change"


# --- the queue

def items(view):
    return [(i["change"], i["state"]) for i in view["queue"]["items"]]


def started(w):
    return [line.split()[1] for line in applied(w)]


def change(w, name, after, body="- [ ] one\n", **kw):
    tasks(w.base / "demo", name, f"Start after {after} is done.\n\n{body}", **kw)


def finishes(w, name):
    """A turn that ticks the only task of `name`."""
    return [lambda cwd: tasks(w.base / "demo", name, "- [x] one\n")]


def test_a_prerequisite_finished_in_the_same_queue_runs_first(make):
    w = make()
    change(w, "add-a", "`add-b`")
    w.agent.turns = [finishes(w, "add-b"), []]
    r = batch(w, "add-a", "add-b")
    assert [i["change"] for i in r.json()["queue"]["items"]] == ["add-b", "add-a"]
    assert items(w.wait(done)) == [("add-b", "done"), ("add-a", "done")] and started(w) == ["add-b", "add-a"]


def test_a_prerequisite_left_unfinished_skips_what_follows_it(make):
    w = make()
    change(w, "add-a", "`add-b`")
    batch(w, "add-a", "add-b")
    view = w.wait(done)
    assert items(view) == [("add-b", "done"), ("add-a", "skipped")] and started(w) == ["add-b"]
    assert view["queue"]["items"][1]["reason"] == "`add-b` is not done (0 of 1 tasks)"


def test_a_skipped_change_adds_no_turn_and_the_queue_goes_on(make):
    w = make()
    change(w, "add-a", "`add-b`")
    batch(w, "add-a", "add-c")  # add-b is not ticked
    view = w.wait(done)
    assert items(view) == [("add-a", "skipped"), ("add-c", "done")] and started(w) == ["add-c"]
    assert "`add-b`" in view["queue"]["items"][0]["reason"] and view["queue"]["reason"] is None
    assert [t.change_name for t in w.repo.chat_turns("default", "demo")] == ["add-c"]
    assert w.http.get("/log/sessions").json()["total"] == 1


@pytest.mark.parametrize("archived, body", [(True, "- [ ] never ticked\n"), (False, "- [x] one\n")])
def test_an_archived_or_fully_ticked_prerequisite_is_done(make, archived, body):
    w = make()
    change(w, "add-a", "`old`")
    tasks(w.base / "demo", "old", body, archived=archived)
    batch(w, "add-a", "add-c")
    assert states(w.wait(done)) == ["done", "done"]


def test_an_unknown_prerequisite_is_named(make):
    w = make()
    change(w, "add-a", "`nope`")
    batch(w, "add-a", "add-c")
    item = w.wait(done)["queue"]["items"][0]
    assert item["state"] == "skipped" and item["reason"] == "`nope` is neither an active nor an archived change"


def test_changes_that_wait_for_each_other_are_skipped_and_the_rest_runs(make):
    w = make()
    change(w, "add-a", "`add-b`")
    change(w, "add-b", "`add-a`")
    batch(w, "add-a", "add-b", "add-c")
    view = w.wait(done)
    assert items(view) == [("add-c", "done"), ("add-a", "skipped"), ("add-b", "skipped")] and started(w) == ["add-c"]
    assert all(i["reason"].endswith("and it waits for this change") for i in view["queue"]["items"][1:])


def test_a_single_apply_ignores_the_line(make):
    w = make()
    change(w, "add-a", "`nope`")
    assert w.post("action", action="apply", change="add-a").status_code == 202
    w.wait()
    assert started(w) == ["add-a"]
