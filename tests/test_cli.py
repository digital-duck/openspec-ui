import io
import json

from sqlmodel import SQLModel

from helpers import happy_runner, make_target_repo, settings_for
from openspec_ui.cli import main
from openspec_ui.db.repository import SqlRepository
from openspec_ui.db.session import make_engine
from openspec_ui.engine import Engine


def test_scripted_session_drives_run_to_done(tmp_path):
    settings = settings_for(tmp_path, make_target_repo(tmp_path))
    db = make_engine(settings); SQLModel.metadata.create_all(db)
    runner = happy_runner()
    factory = lambda: Engine(SqlRepository(db), settings, lambda: runner)

    def call(*argv):
        out = io.StringIO()
        code = main(list(argv), engine_factory=factory, out=out)
        return code, json.loads(out.getvalue()) if out.getvalue() else None

    code, run = call("new", "demo", "--intent", "x")
    rid = run["id"]
    gates = []
    while True:
        _, run = call("advance", rid)
        if run["state"] == "done":
            break
        gates.append(run["pending_gate"])
        code, d = call("decide", rid, run["pending_gate"], "approve", "--user", "wen")
        assert code == 0 and d["user_id"] == "wen"
    assert gates == ["proposal", "design", "tasks", "before_apply", "after_tests"]
    _, trace = call("trace", rid)
    assert trace["events"] and "scope" in trace
    _, runs = call("runs")
    assert runs[0]["state"] == "done"


def test_cli_reports_gate_errors(tmp_path, capsys):
    settings = settings_for(tmp_path, make_target_repo(tmp_path))
    db = make_engine(settings); SQLModel.metadata.create_all(db)
    factory = lambda: Engine(SqlRepository(db), settings, lambda: happy_runner())
    out = io.StringIO()
    main(["new", "demo"], engine_factory=factory, out=out)
    rid = json.loads(out.getvalue())["id"]
    code = main(["decide", rid, "proposal", "approve"], engine_factory=factory, out=io.StringIO())
    assert code == 2 and "not waiting" in capsys.readouterr().err
