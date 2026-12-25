"""Create or update the database schema with the migrations that ship in the package.

`openspec-console migrate` calls `upgrade`; `serve` calls `ensure_current` and never migrates by itself.
"""

from __future__ import annotations

from pathlib import Path

from alembic import command
from alembic.config import Config
from alembic.runtime.migration import MigrationContext
from alembic.script import ScriptDirectory
from sqlalchemy import create_engine
from sqlalchemy.engine import make_url

from ..config import Settings
from .session import ensure_folder

MIGRATIONS = Path(__file__).resolve().parent.parent / "migrations"
FIX = "run `openspec-console migrate`"


class SchemaError(RuntimeError):
    """The database is not at the schema this version needs; the message says what to run."""


def alembic_config(url: str) -> Config:
    cfg = Config()
    cfg.set_main_option("script_location", str(MIGRATIONS))
    cfg.set_main_option("sqlalchemy.url", url.replace("%", "%%"))
    return cfg


def head(url: str) -> str | None:
    return ScriptDirectory.from_config(alembic_config(url)).get_current_head()


def current(url: str) -> str | None:
    """The revision the database is at, or None when it has no schema (or does not exist yet)."""
    parsed = make_url(url)
    if parsed.get_backend_name() == "sqlite" and parsed.database and parsed.database != ":memory:" and not Path(parsed.database).is_file():
        return None  # connecting would create an empty file; a missing one simply has no schema
    engine = create_engine(url)
    try:
        with engine.connect() as connection:
            return MigrationContext.configure(connection).get_current_revision()
    finally:
        engine.dispose()


def ensure_current(settings: Settings) -> None:
    """Raise SchemaError unless the schema is the current one. Reads only: a missing database file is not created."""
    url = settings.database_url
    wanted = head(url)
    try:
        found = current(url)
    except Exception as e:  # an unreachable or unreadable database
        raise SchemaError(f"cannot read the database at {url!r} ({e}); check OPENSPEC_UI_DATABASE_URL, then {FIX}") from None
    if found is None:
        raise SchemaError(f"the database at {url!r} has no schema: {FIX}")
    if found != wanted:
        raise SchemaError(f"the database schema is at {found} and this version needs {wanted}: {FIX}")


def upgrade(settings: Settings) -> str:
    """Bring the schema to the current version, creating the database first. Returns what was done, in a line."""
    url = settings.database_url
    ensure_folder(url)
    wanted, before = head(url), current(url)
    if before == wanted:
        return f"the database is already current ({wanted})"
    command.upgrade(alembic_config(url), "head")
    return ("created the database schema" if before is None else f"upgraded the schema from {before}") + f" to {wanted}"
