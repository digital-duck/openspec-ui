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


@pytest.mark.parametrize("command", [
    'd=$(mktemp -d)\nrm -rf "$d"',
    'd=$(mktemp -d); cd "$d" && make test; rm -rf "$d"',
    'tmp="$(mktemp -d /tmp/x.XXXX)"; rm -rf "$tmp"/sub "${tmp}"',
    "t=`mktemp`; rm -f $t",
    "rm -rf /tmp/demo-1",
    "rm -rf /var/tmp/demo /tmp/other 2>/dev/null || true",
    'rm -rf "$TMPDIR/demo"',
    "rmdir /tmp/demo",
])
def test_cleaning_up_a_scratch_folder_is_not_destructive(command):
    assert looks_destructive("Bash", {"command": command}) is None


@pytest.mark.parametrize("command", [
    'rm -rf "$d"',                                   # not known to be temp
    'd=$(mktemp -d); d=$HOME; rm -rf "$d"',          # set again
    'd=$(mktemp -d); rm -rf "$d"/..',
    'd=$(mktemp -d); rm -rf "$d"; rm -rf ~/work',
    'd=$(mktemp -d); rm -rf "$d" ~/work',
    "rm -rf /tmp",
    "rm -rf /tmp/",
    "rm -rf /tmp/*",
    "rm -rf /tmp/../home/me",
    "rm -rf /tmp/$X",
    "rm -rf /tmp/x --no-preserve-root",
    "rm /tmp/x; sudo rm /tmp/y",
    "git rm -rf /tmp/x",
    "ls /tmp | xargs rm -rf",
    "rm -rf $(mktemp -d)/../..",
])
def test_anything_beyond_scratch_cleanup_is_still_destructive(command):
    assert looks_destructive("Bash", {"command": command})
