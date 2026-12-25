import pytest

from openspec_ui.cli import _parser, main


def test_only_serve_ui_and_migrate_remain(capsys):
    commands = _parser()._subparsers._group_actions[0].choices
    assert sorted(commands) == ["migrate", "serve", "ui"]  # the retired workflow commands stay gone; `migrate` makes the database
    assert _parser().parse_args(["serve", "--demo"]).demo is True
    for gone in ("runs", "new", "advance", "decide", "answer", "trace", "status", "reindex"):
        with pytest.raises(SystemExit):
            main([gone])
    assert "invalid choice" in capsys.readouterr().err
