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
            "OPENSPEC_UI_TARGET_REPO": "/tmp/repo",
            "OPENSPEC_UI_TEST_COMMAND": "npm test",
            "OPENSPEC_UI_BIND_PORT": "9000",
        }
    )
    assert s.database_url == "postgresql://x/y"
    assert s.target_repo == Path("/tmp/repo")
    assert s.test_command == "npm test"
    assert s.bind_port == 9000
