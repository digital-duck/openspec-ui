import subprocess
from pathlib import Path

from openspec_ui.runner.worktree import create_worktree, git, remove_worktree


def make_repo(tmp_path: Path) -> Path:
    repo = tmp_path / "repo"
    repo.mkdir()
    for args in (["init", "-q", "-b", "main"], ["config", "user.email", "t@t"], ["config", "user.name", "t"]):
        subprocess.run(["git", *args], cwd=repo, check=True)
    (repo / "a.txt").write_text("a\n")
    subprocess.run(["git", "add", "."], cwd=repo, check=True)
    subprocess.run(["git", "commit", "-qm", "init"], cwd=repo, check=True)
    return repo


def test_worktree_isolated_from_original_checkout(tmp_path):
    repo = make_repo(tmp_path)
    wt = create_worktree(repo, "add-x", tmp_path / "wts")
    assert wt.path.is_dir() and wt.branch.startswith("ui/add-x-")
    assert git(wt.path, "rev-parse", "--abbrev-ref", "HEAD") == wt.branch

    (wt.path / "new.txt").write_text("agent edit\n")
    (wt.path / "a.txt").write_text("changed\n")

    assert not (repo / "new.txt").exists()
    assert (repo / "a.txt").read_text() == "a\n"
    assert git(repo, "status", "--porcelain") == ""
    assert git(repo, "rev-parse", "--abbrev-ref", "HEAD") == "main"


def test_two_runs_get_distinct_worktrees_and_cleanup(tmp_path):
    repo = make_repo(tmp_path)
    a = create_worktree(repo, "c", tmp_path / "wts")
    b = create_worktree(repo, "c", tmp_path / "wts")
    assert a.path != b.path and a.branch != b.branch
    remove_worktree(a, delete_branch=True)
    assert not a.path.exists()
    assert a.branch not in git(repo, "branch", "--list")
    assert b.path.exists()
