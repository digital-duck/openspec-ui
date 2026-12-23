import pytest

from openspec_ui.destructive import looks_destructive


@pytest.mark.parametrize("command", [
    "rm -rf build", "cd x && rm a.txt", "/bin/rm a", "ls | xargs rm", "rtk proxy rm a", "git rm -q f", "rmdir d",
    "sudo apt remove x", "find . -name '*.pyc' -delete", "dd if=/dev/zero of=disk", "truncate -s0 log",
    "git reset --hard HEAD~1", "git -C repo clean -fdx", "git restore .", "git checkout -- a.py", "git checkout .",
    "git push --force", "git push -f origin main", "git push origin --delete x", "git push origin :x", "git branch -D x",
    "git stash drop", "sqlite3 a.db 'DELETE FROM runs'", "psql -c \"drop table users\"", "echo 'TRUNCATE TABLE t' | mysql",
    "python -c 'import shutil; shutil.rmtree(\"d\")'", "python - <<'E'\nimport os\nos.remove('x')\nE",
    "node -e 'fs.rmSync(\"d\")'", "docker system prune -af", "kubectl delete pod x", "gh repo delete o/r",
    "terraform destroy -auto-approve",
])
def test_destructive_commands(command):
    assert looks_destructive("Bash", {"command": command})


@pytest.mark.parametrize("command", [
    "pytest -q", "ls -la", "docker run --rm img", "cat rm.txt", "grep -n format a.py", "git status", "git push",
    "git push origin main", "git checkout main", "git checkout -b new", "git commit -m 'update docs'",
    "git log --diff-filter=D", "SELECT * FROM deleted_items", "sed -n 1,9p transform.py", "npm run build",
])
def test_ordinary_commands(command):
    assert looks_destructive("Bash", {"command": command}) is None


def test_other_tools_are_judged_by_name():
    assert looks_destructive("mcp__db__delete_rows", {}) and looks_destructive("mcp__drive__trash_file", {})
    assert looks_destructive("Write", {"file_path": "a", "content": "rm -rf /"}) is None
    assert looks_destructive("Edit", {}) is None
