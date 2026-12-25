"""`openspec-console migrate` and the schema check at start (package-openspec-console)."""
from dataclasses import replace
from pathlib import Path

import pytest
from sqlalchemy import create_engine, inspect, text

from helpers import settings_for
from openspec_ui import cli
from openspec_ui.db import migrate
from openspec_ui.db.migrate import SchemaError, ensure_current, upgrade

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def settings(tmp_path):
    return replace(settings_for(tmp_path), database_url=f"sqlite:///{tmp_path / 'data' / 'c.sqlite3'}")


def tables(settings):
    return set(inspect(create_engine(settings.database_url)).get_table_names())


def test_a_new_database_is_created_with_its_folder_and_is_then_current(settings):
    assert "created the database schema" in upgrade(settings)
    assert {"chat_session", "alembic_version"} <= tables(settings)
    ensure_current(settings)  # no error


def test_running_it_again_changes_nothing(settings):
    upgrade(settings)
    assert "already current" in upgrade(settings)


def test_an_old_database_is_upgraded_and_rows_are_kept(settings):
    from alembic import command
    command.upgrade(migrate.alembic_config(settings.database_url), "0003")
    engine = create_engine(settings.database_url)
    with engine.begin() as c:
        c.execute(text("insert into alembic_version select 'x' where 0"))  # no-op: the table is there
        before = c.execute(text("select count(*) from chat_session")).scalar()
    assert "upgraded the schema from 0003" in upgrade(settings)
    assert create_engine(settings.database_url).connect().execute(text("select count(*) from chat_session")).scalar() == before
    ensure_current(settings)


def test_start_refuses_a_missing_database_without_creating_it(settings):
    with pytest.raises(SchemaError, match="no schema.*openspec-console migrate"):
        ensure_current(settings)
    assert not Path(settings.database_url.removeprefix("sqlite:///")).exists()


def test_start_refuses_an_empty_database(settings, tmp_path):
    Path(settings.database_url.removeprefix("sqlite:///")).parent.mkdir(parents=True)
    create_engine(settings.database_url).connect().close()
    with pytest.raises(SchemaError, match="no schema"):
        ensure_current(settings)


def test_start_refuses_an_older_schema_and_does_not_migrate_it(settings):
    from alembic import command
    command.upgrade(migrate.alembic_config(settings.database_url), "0002")
    with pytest.raises(SchemaError, match="at 0002.*openspec-console migrate"):
        ensure_current(settings)
    assert migrate.current(settings.database_url) == "0002"  # untouched


def test_the_cli_migrate_prints_what_it_did_and_serve_stops_on_a_bad_database(settings, monkeypatch, capsys):
    monkeypatch.setenv("OPENSPEC_UI_DATABASE_URL", settings.database_url)
    assert cli.main(["serve"]) == 1
    assert "openspec-console migrate" in capsys.readouterr().err
    assert cli.main(["migrate"]) == 0
    assert "created the database schema" in capsys.readouterr().out


def test_the_migrations_are_inside_the_package_and_declared_as_package_data():
    here = Path(migrate.__file__).resolve().parent.parent / "migrations"
    assert (here / "env.py").is_file() and len(list((here / "versions").glob("0*.py"))) >= 4
    assert "migrations/versions/*.py" in (ROOT / "pyproject.toml").read_text()
