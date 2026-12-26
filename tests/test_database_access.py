"""database-access: several users of one SQLite file, and no SQLite-only statements elsewhere."""

import os
import sqlite3
import subprocess
import sys
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine

import openspec_ui
from openspec_ui.config import Settings
from openspec_ui.db.session import BUSY_TIMEOUT_MS, configure_sqlite, make_engine


def engine_for(path: Path):
    return make_engine(Settings(database_url=f"sqlite:///{path}"))


def pragma(engine, name):
    with engine.connect() as c:
        return c.exec_driver_sql(f"PRAGMA {name}").scalar()


def made_table(path: Path, mode: str = "delete") -> None:
    c = sqlite3.connect(path)
    c.execute(f"PRAGMA journal_mode={mode}")
    c.execute("create table t(x integer)")
    c.execute("insert into t values (1)")
    c.commit()
    c.close()


def holder(path: Path):
    """A plain connection that holds a write lock until it commits."""
    c = sqlite3.connect(path, isolation_level=None)
    c.execute("BEGIN IMMEDIATE")
    c.execute("insert into t values (99)")
    return c


def test_file_database_waits_30_seconds_and_uses_wal(tmp_path):
    engine = engine_for(tmp_path / "a.db")
    assert BUSY_TIMEOUT_MS == 30_000
    assert pragma(engine, "busy_timeout") == 30_000
    assert pragma(engine, "journal_mode") == "wal"


def test_second_writer_waits_beyond_the_default_and_completes(tmp_path):
    path = tmp_path / "w.db"
    made_table(path, "wal")
    engine = engine_for(path)
    first = holder(path)
    outcome = {}

    def second():
        start = time.time()
        try:
            with engine.begin() as c:
                c.exec_driver_sql("insert into t values (2)")
            outcome["ok"] = time.time() - start
        except Exception as exc:  # noqa: BLE001
            outcome["error"] = exc

    thread = threading.Thread(target=second)
    thread.start()
    time.sleep(6)  # longer than the driver's own 5 seconds
    assert thread.is_alive(), "the writer should still be waiting"
    first.execute("COMMIT")
    first.close()
    thread.join(10)
    assert "error" not in outcome, outcome
    assert outcome["ok"] >= 5.5
    with engine.connect() as c:
        assert c.exec_driver_sql("select count(*) from t").scalar() == 3


def test_reader_sees_last_commit_during_a_write(tmp_path):
    path = tmp_path / "r.db"
    made_table(path, "wal")
    engine = engine_for(path)
    first = holder(path)
    start = time.time()
    with engine.connect() as c:
        rows = c.exec_driver_sql("select count(*) from t").scalar()
    assert rows == 1 and time.time() - start < 1
    first.execute("ROLLBACK")
    first.close()


def test_existing_rollback_file_is_switched_and_keeps_its_rows(tmp_path):
    path = tmp_path / "old.db"
    made_table(path, "delete")
    assert sqlite3.connect(path).execute("PRAGMA journal_mode").fetchone()[0] == "delete"
    engine = engine_for(path)
    assert pragma(engine, "journal_mode") == "wal"
    with engine.connect() as c:
        assert c.exec_driver_sql("select x from t").scalars().all() == [1]
    # a process of an older version, opening the file afterwards, still works
    old = sqlite3.connect(path)
    old.execute("insert into t values (3)")
    old.commit()
    assert old.execute("select count(*) from t").fetchone()[0] == 2
    old.close()


def test_memory_database_starts_without_a_wal_file(tmp_path):
    engine = make_engine(Settings(database_url="sqlite://"))
    assert pragma(engine, "busy_timeout") == 30_000
    assert pragma(engine, "journal_mode") == "memory"
    assert not list(tmp_path.iterdir())


def test_other_database_gets_nothing():
    # A stand-in for an engine of another dialect: registering a listener on it would raise.
    stand_in = SimpleNamespace(dialect=SimpleNamespace(name="postgresql"))
    configure_sqlite(stand_in, "app")  # returns without registering anything


def test_two_processes_write_one_file_without_a_locked_error(tmp_path):
    path = tmp_path / "p.db"
    made_table(path, "delete")
    src = str(Path(openspec_ui.__file__).resolve().parents[1])
    script = (
        "import sys\n"
        "from openspec_ui.config import Settings\n"
        "from openspec_ui.db.session import make_engine\n"
        f"e = make_engine(Settings(database_url='sqlite:///{path}'))\n"
        "for i in range(60):\n"
        "    with e.begin() as c:\n"
        "        c.exec_driver_sql('insert into t values (%s)' % (int(sys.argv[1]) * 1000 + i))\n"
    )
    env = {**os.environ, "PYTHONPATH": src}
    procs = [subprocess.Popen([sys.executable, "-c", script, str(n)], env=env, stderr=subprocess.PIPE) for n in (1, 2)]
    for p in procs:
        _, err = p.communicate(timeout=60)
        assert p.returncode == 0, err.decode()
    assert sqlite3.connect(path).execute("select count(*) from t").fetchone()[0] == 1 + 120
