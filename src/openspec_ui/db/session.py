"""Engine creation. The database URL comes from Settings and nowhere else."""

from __future__ import annotations

from pathlib import Path

from sqlalchemy import create_engine, event
from sqlalchemy.engine import Engine, make_url

from ..config import Settings


def ensure_folder(url: str) -> None:
    """A database kept in a file needs its folder; other databases are left alone."""
    parsed = make_url(url)
    if parsed.get_backend_name() == "sqlite" and parsed.database and parsed.database != ":memory:":
        Path(parsed.database).parent.mkdir(parents=True, exist_ok=True)


# How long a connection waits for a lock held by another connection or process.
BUSY_TIMEOUT_MS = 30_000


def _is_memory(database: str | None) -> bool:
    return not database or database == ":memory:" or database.startswith("file::memory:")


def configure_sqlite(engine: Engine, database: str | None) -> None:
    """Make several users of one SQLite file safe: wait for locks, and let readers pass a writer.

    This is the only place that sends SQLite-specific statements; the repository stays portable.
    Another database, or a SQLite one in memory, gets none of it. The journal mode is asked for,
    not required: on a filesystem that cannot use it SQLite keeps its mode and the Console works.
    """
    if engine.dialect.name != "sqlite":
        return
    in_file = not _is_memory(database)

    @event.listens_for(engine, "connect")
    def _on_connect(dbapi_connection, _record):  # noqa: ANN001
        cursor = dbapi_connection.cursor()
        try:
            cursor.execute(f"PRAGMA busy_timeout={BUSY_TIMEOUT_MS}")  # first, so the next one waits too
            if in_file:
                cursor.execute("PRAGMA journal_mode=WAL")
        finally:
            cursor.close()


def make_engine(settings: Settings) -> Engine:
    ensure_folder(settings.database_url)
    engine = create_engine(settings.database_url)
    configure_sqlite(engine, make_url(settings.database_url).database)
    return engine
