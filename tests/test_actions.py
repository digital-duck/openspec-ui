"""What each workflow button sends, which are enabled, and in what order."""
import pytest

from openspec_ui.actions import listed, prompt
from openspec_ui.phase import phase


@pytest.fixture
def root(tmp_path):
    for folder, doc, text in (("changes/idea", "explore", "x"), ("changes/add-x", "tasks", "- [ ] a\n"),
                              ("changes/archive/2026-01-01-old", "proposal", "x")):
        path = tmp_path / "openspec" / folder
        path.mkdir(parents=True)
        (path / f"{doc}.md").write_text(text)
    return tmp_path


def send(root, action, change=None, name=None):
    return prompt(action, "demo", root, change, name)


@pytest.mark.parametrize("action, change, expected", [
    ("explore", None, "/openspec-explore (store `demo`)"),
    ("explore", "add-x", "/openspec-explore add-x (store `demo`)"),
    ("explore", "old", "/openspec-explore old (store `demo`)"),
    ("design", None, "/openspec-propose (store `demo`)"),
    ("design", "idea", "/openspec-propose idea (store `demo`)"),
    ("design", "planned", "/openspec-propose planned (store `demo`)"),
    ("design", "add-x", "/openspec-propose add-x (store `demo`)"),
    ("apply", "add-x", "/openspec-apply-change add-x (store `demo`)"),
    ("archive", "add-x", "/openspec-archive-change add-x (store `demo`)"),
])
def test_each_actions_text(root, action, change, expected):
    assert send(root, action, change) == expected


def test_saving_an_exploration_names_the_change_and_the_file(root):
    text = send(root, "save", name=" add-new ")
    assert "`explore.md`" in text and "`add-new`" in text and "(store `demo`)" in text and "openspec new change" in text


@pytest.mark.parametrize("action, change, name", [
    ("apply", None, None), ("archive", "planned", None), ("apply", "old", None), ("design", "old", None),
    ("save", None, ""), ("save", None, "../x"), ("save", None, "Bad Name"), ("save", None, "old"), ("delete", "add-x", None),
])
def test_what_is_refused(root, action, change, name):
    with pytest.raises(ValueError):
        send(root, action, change, name)


@pytest.mark.parametrize("at, first", [("explore", "explore"), ("design", "design"), ("build", "apply"), ("archive", "archive")])
def test_the_order_is_fixed_and_the_step_that_fits_the_phase_is_suggested(root, at, first):
    found = listed("demo", root, "add-x", at, talked=True)
    assert [a["id"] for a in found] == ["explore", "design", "apply", "archive", "save"]
    assert [a["id"] for a in found if a["suggested"]] == [first]


def test_enabled_buttons(root):
    enabled = lambda change, talked=False: {a["id"] for a in listed("demo", root, change, phase(root, change), talked) if a["enabled"]}
    assert enabled(None) == {"explore", "design"}
    assert enabled("add-x", True) == {"explore", "design", "apply", "archive", "save"}
    assert enabled("old") == {"explore"}
