"""Engine creation. The database URL comes from Settings and nowhere else."""

from __future__ import annotations

from pathlib import Path

from sqlalchemy import create_engine
from sqlalchemy.engine import Engine, make_url

from ..config import Settings


def ensure_folder(url: str) -> None:
    """A database kept in a file needs its folder; other databases are left alone."""
    parsed = make_url(url)
    if parsed.get_backend_name() == "sqlite" and parsed.database and parsed.database != ":memory:":
        Path(parsed.database).parent.mkdir(parents=True, exist_ok=True)


def make_engine(settings: Settings) -> Engine:
    ensure_folder(settings.database_url)
    return create_engine(settings.database_url)
