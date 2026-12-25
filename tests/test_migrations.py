from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, inspect

ROOT = Path(__file__).resolve().parents[1]


def alembic_cfg(url: str) -> Config:
    cfg = Config(str(ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(ROOT / "src" / "openspec_ui" / "migrations"))
    cfg.set_main_option("sqlalchemy.url", url)
    return cfg


def test_upgrade_head_creates_schema(tmp_path):
    url = f"sqlite:///{tmp_path / 'm.db'}"
    command.upgrade(alembic_cfg(url), "head")
    tables = set(inspect(create_engine(url)).get_table_names())
    assert {"run", "decision", "event", "test_evidence", "alembic_version"} <= tables


def test_downgrade_then_upgrade(tmp_path):
    url = f"sqlite:///{tmp_path / 'm.db'}"
    cfg = alembic_cfg(url)
    command.upgrade(cfg, "head")
    command.downgrade(cfg, "base")
    assert "run" not in inspect(create_engine(url)).get_table_names()
    command.upgrade(cfg, "head")


def test_models_match_migration(tmp_path):
    """Migrated schema has the same tables and columns as the models."""
    from sqlmodel import SQLModel

    import openspec_ui.db.models  # noqa: F401

    url = f"sqlite:///{tmp_path / 'm.db'}"
    command.upgrade(alembic_cfg(url), "head")
    insp = inspect(create_engine(url))
    for name, table in SQLModel.metadata.tables.items():
        assert {c["name"] for c in insp.get_columns(name)} == set(table.columns.keys()), name
