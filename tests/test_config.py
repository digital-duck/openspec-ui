from pathlib import Path

from openspec_ui.config import load_settings


def test_defaults_are_local_and_loopback():
    s = load_settings({})
    assert s.bind_host == "127.0.0.1"
    assert s.database_url.startswith("sqlite:///")
    assert s.user_id == "local"


def test_env_overrides():
    s = load_settings(
        {
            "OPENSPEC_UI_DATABASE_URL": "postgresql://x/y",
            "OPENSPEC_UI_WORKTREE_DIR": "/tmp/wt",
            "OPENSPEC_UI_BIND_PORT": "9000",
        }
    )
    assert s.database_url == "postgresql://x/y"
    assert s.worktree_dir == Path("/tmp/wt")
    assert s.bind_port == 9000


def test_worktree_dir_defaults_to_where_graph_store_clones():
    assert load_settings({}).worktree_dir == Path("~/openspec/worktree").expanduser()


def test_the_gated_workflow_settings_are_gone():
    s = load_settings({"OPENSPEC_UI_TARGET_REPO": "/tmp/repo", "OPENSPEC_UI_TEST_COMMAND": "npm test"})
    assert not hasattr(s, "target_repo") and not hasattr(s, "test_command")
