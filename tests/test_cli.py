import pytest

from openspec_ui.cli import _parser, main


def test_only_serve_and_ui_remain(capsys):
    commands = _parser()._subparsers._group_actions[0].choices
    assert sorted(commands) == ["serve", "ui"]
    assert _parser().parse_args(["serve", "--demo"]).demo is True
    for gone in ("runs", "new", "advance", "decide", "answer", "trace", "status", "reindex"):
        with pytest.raises(SystemExit):
            main([gone])
    assert "invalid choice" in capsys.readouterr().err
