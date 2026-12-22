import pytest

from openspec_ui.phase import applied, phase


def change(root, name="add-x", folder="changes", **files):
    path = root / "openspec" / folder / name
    path.mkdir(parents=True)
    for doc, text in files.items():
        (path / f"{doc}.md").write_text(text)
    return root


@pytest.mark.parametrize("files, was_applied, expected", [
    ({}, False, "explore"),
    ({"explore": "notes"}, False, "explore"),
    ({"proposal": "why"}, False, "design"),
    ({"proposal": "why", "tasks": "- [ ] a\n"}, False, "design"),
    ({"proposal": "why", "tasks": "- [ ] a\n"}, True, "build"),
    ({"tasks": "- [x] a\n- [ ] b\n"}, False, "build"),
    ({"tasks": "- [x] a\n- [X] b\n"}, False, "archive"),
])
def test_phase_of_a_change(tmp_path, files, was_applied, expected):
    assert phase(change(tmp_path, **files), "add-x", was_applied) == expected


def test_no_change_or_a_missing_one_is_explore(tmp_path):
    for name in (None, "", "nope", "../..", "*"):
        assert phase(tmp_path, name) == "explore"


@pytest.mark.parametrize("folder", ["2026-01-02-add-x", "add-x"])
def test_an_archived_change(tmp_path, folder):
    assert phase(change(tmp_path, folder, "changes/archive", proposal="x"), "add-x") == "archive"


def test_another_changes_archive_is_not_this_one(tmp_path):
    assert phase(change(tmp_path, "2026-01-02-also-add-x", "changes/archive", proposal="x"), "add-x") == "explore"


@pytest.mark.parametrize("text, selected, expected", [
    ("/openspec-apply-change add-x", None, True),
    ("/openspec-apply-change", "add-x", True),
    ("/openspec-apply-change add-y", "add-x", False),
    ("please apply add-x", "add-x", False),
    ("/openspec-explore", "add-x", False),
])
def test_applied(text, selected, expected):
    assert applied("add-x", [(text, selected)]) is expected
