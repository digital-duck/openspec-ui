"""Worktrees of changes, against real git repos."""
import os
import shutil
from concurrent.futures import ThreadPoolExecutor

import pytest

import git_repos as g
from openspec_ui import worktrees as wt


@pytest.fixture
def base(tmp_path):
    return tmp_path / "wts"


@pytest.fixture
def code(tmp_path, base):
    return g.make_clone(tmp_path, base)


def make(code, base, change="add-a"):
    path = wt.folder(code, base, change)
    return path, wt.ensure(code, path, change)


# --- where things are

def test_only_a_clone_with_its_documents_elsewhere_has_worktrees(tmp_path, base, code):
    store = tmp_path / "store"
    own = tmp_path / "own"
    g.git(tmp_path, "init", "-q", str(own))
    assert wt.applies(code, store, base)
    assert not wt.applies(own, store, base)
    assert not wt.applies(code, code, base) and not wt.applies(code, code / "docs", base)  # documents inside the code
    assert not wt.applies(base, store, base)
    (base / "plain").mkdir()
    assert not wt.applies(base / "plain", store, base)  # not a git repo
    link = tmp_path / "link"
    os.symlink(code, link)
    assert wt.applies(link, store, base) and wt.folder(link, base, "add-a") == wt.folder(code, base, "add-a")
    path, _ = make(code, base)
    assert path == base.resolve() / ".changes" / "code" / "add-a" and not wt.applies(path, store, base)


@pytest.mark.parametrize("name, ok", [("add-a", True), ("demo__add", True), ("../x", False), ("a/b", False), ("", False),
                                      (None, False), ("-x", False), (".x", False)])
def test_names_that_can_be_a_folder(name, ok):
    assert wt.nameable(name) is ok


# --- making one

def test_a_new_one_starts_from_the_remotes_default_branch(tmp_path, base, code):
    newer = g.commit(tmp_path / "code-seed", "later.py")
    g.git(tmp_path / "code-seed", "push", "-q", "origin", "main")  # the clone does not know it yet
    path, notes = make(code, base)
    assert notes == [] and g.git(path, "rev-parse", "HEAD") == newer
    assert g.git(path, "branch", "--show-current") == "openspec/add-a"
    assert g.git(code, "branch", "--show-current") == "main"


def test_an_existing_one_is_used_with_the_work_it_holds(code, base):
    path, _ = make(code, base)
    (path / "half.py").write_text("half")
    assert make(code, base) == (path, []) and (path / "half.py").read_text() == "half"


def test_a_local_branch_is_continued(code, base):
    path, _ = make(code, base)
    tip = g.commit(path, "a.py")
    g.git(code, "worktree", "remove", str(path))
    make(code, base)
    assert g.git(path, "rev-parse", "HEAD") == tip


def test_a_remote_branch_is_continued(tmp_path, code, base):
    seed = tmp_path / "code-seed"
    g.git(seed, "checkout", "-qb", "openspec/add-a")
    tip = g.commit(seed, "a.py")
    g.git(seed, "push", "-q", "origin", "openspec/add-a")
    path, _ = make(code, base)
    assert g.git(path, "rev-parse", "HEAD") == tip and g.git(path, "branch", "--show-current") == "openspec/add-a"


def test_a_folder_deleted_by_hand_is_made_again(code, base):
    path, _ = make(code, base)
    tip = g.commit(path, "a.py")
    shutil.rmtree(path)
    make(code, base)
    assert g.git(path, "rev-parse", "HEAD") == tip


def test_without_the_remote_it_goes_on_and_says_so(tmp_path, code, base):
    (tmp_path / "code.git").rename(tmp_path / "gone")
    path, notes = make(code, base)
    assert wt.exists(path) and len(notes) == 1 and "could not be updated" in notes[0]


def test_what_git_refuses_is_an_error_and_can_be_tried_again(code, base):
    path = wt.folder(code, base, "add-a")
    path.mkdir(parents=True)
    (path / "in-the-way").write_text("x")
    with pytest.raises(wt.WorktreeError, match="already exists"):
        wt.ensure(code, path, "add-a")
    assert (path / "in-the-way").exists()
    (path / "in-the-way").unlink()
    wt.ensure(code, path, "add-a")
    assert wt.exists(path)


def test_several_at_once(code, base):
    names = [f"add-{n}" for n in "abcd"] * 2
    with ThreadPoolExecutor(8) as pool:
        list(pool.map(lambda n: make(code, base, n), names))
    assert sorted(wt.all_touched(code, base)) == ["add-a", "add-b", "add-c", "add-d"]


# --- what it lacks

def test_what_git_does_not_carry_over_is_named_and_not_copied(code, base):
    (code / ".env").write_text("SECRET=abc")
    (code / "node_modules" / "x").mkdir(parents=True)
    (code / "node_modules" / "x" / "i.js").write_text("")
    (code / "new.py").write_text("")
    (code / "api.py").write_text("edited")
    path, notes = make(code, base)
    text = " ".join(notes)
    assert "`.env`, `new.py`, `node_modules/`" in text and "i.js" not in text and "not committed" in notes[1] and "`api.py`" in notes[1]
    assert "abc" not in text
    assert not any((path / n).exists() for n in (".env", "node_modules", "new.py")) and (path / "api.py").read_text() == "one\n"


def test_a_long_list_is_cut():
    assert wt.names([f"f{n}" for n in range(33)]).endswith("`f29` and 3 more")


# --- what it touches

def test_touched_files_are_those_committed_edited_and_new(tmp_path, code, base):
    path, _ = make(code, base)
    assert wt.touched(code, path) == set()
    g.commit(path, "done.py")
    (path / "api.py").write_text("two\n")
    (path / "new.py").write_text("")
    (path / ".env").write_text("")
    assert wt.touched(code, path) == {"done.py", "api.py", "new.py"}
    g.commit(tmp_path / "code-seed", "main.py")  # work of others on the default branch is not this change's
    g.git(tmp_path / "code-seed", "push", "-q", "origin", "main")
    g.git(code, "fetch", "-q")
    assert "main.py" not in wt.touched(code, path)


# --- merged, and removing one

def remove(code, base, change="add-a", seen=()):
    wt.remove(code, wt.folder(code, base, change), change, seen)


def test_merged_also_by_squashing_is_removed_with_its_branch(tmp_path, code, base, monkeypatch):
    path, _ = make(code, base)
    tip = g.commit(path, "a.py")  # never reaches main as this commit, as after a squash
    log = g.fake_gh(tmp_path / "bin", monkeypatch, [tip])
    assert wt.unmerged(code, "add-a") is None
    remove(code, base)
    assert not path.exists() and not g.git(code, "branch", "--list", "openspec/add-a")
    assert "--head openspec/add-a --state merged" in log.read_text()
    assert wt.unmerged(code, "add-a") is None  # no branch any more


def test_an_old_gh_is_asked_in_the_words_it_knows(tmp_path, code, base, monkeypatch):
    path, _ = make(code, base)
    g.fake_gh(tmp_path / "bin", monkeypatch, [g.commit(path, "a.py")], old=True)
    assert wt.merged(code, "add-a") == (True, "")
    g.commit(path, "b.py")
    assert wt.merged(code, "add-a")[0] is False
    g.fake_gh(tmp_path / "bin", monkeypatch, old=True)
    assert "no merged pull request" in wt.merged(code, "add-a")[1]


def test_not_merged_is_kept_and_says_how_to_do_it_by_hand(tmp_path, code, base, monkeypatch):
    path, _ = make(code, base)
    g.fake_gh(tmp_path / "bin", monkeypatch)
    found = wt.removal(code, path, "add-a")
    assert not found.allowed and "no merged pull request" in found.reason and len(found.by_hand) == 2
    assert wt.unmerged(code, "add-a") == "`add-a` is not merged yet"
    with pytest.raises(wt.WorktreeError, match="no merged pull request"):
        remove(code, base)
    assert path.exists()
    for line in found.by_hand:  # the commands work as shown
        assert os.system(f"{line} >/dev/null 2>&1") == 0
    assert not path.exists()


def test_when_github_cannot_be_asked_it_is_kept(tmp_path, code, base, monkeypatch):
    path, _ = make(code, base)
    g.fake_gh(tmp_path / "bin", monkeypatch, fails="not logged in")
    found = wt.removal(code, path, "add-a")
    assert not found.allowed and "not logged in" in found.reason and found.by_hand
    assert "could not be confirmed" in wt.unmerged(code, "add-a")
    (tmp_path / "only-git").mkdir()
    os.symlink(shutil.which("git"), tmp_path / "only-git" / "git")
    monkeypatch.setenv("PATH", str(tmp_path / "only-git"))
    assert "cannot run `gh`" in wt.removal(code, path, "add-a").reason


def test_work_that_would_be_lost_keeps_it(tmp_path, code, base, monkeypatch):
    path, _ = make(code, base)
    tip = g.commit(path, "a.py")
    g.fake_gh(tmp_path / "bin", monkeypatch, [tip])
    (path / "new.py").write_text("")
    assert "not committed: `new.py`" in wt.removal(code, path, "add-a").reason
    g.commit(path, "new.py")
    found = wt.removal(code, path, "add-a")
    assert "not in the merged pull request" in found.reason and not found.by_hand
    g.git(path, "checkout", "-q", "--detach")
    assert "no branch" in wt.removal(code, path, "add-a").reason
    with pytest.raises(wt.WorktreeError):
        remove(code, base)
    assert path.exists()


def test_ignored_files_that_go_with_it_must_have_been_shown(tmp_path, code, base, monkeypatch):
    path, _ = make(code, base)
    g.fake_gh(tmp_path / "bin", monkeypatch, [g.commit(path, "a.py")])
    (path / ".env").write_text("")
    assert wt.removal(code, path, "add-a").lost == (".env",)
    with pytest.raises(wt.WorktreeError, match="`.env`"):
        remove(code, base)
    remove(code, base, seen=[".env"])
    assert not path.exists()
