"""Engine creation. The database URL comes from Settings and nowhere else."""

from __future__ import annotations

from sqlalchemy import create_engine
from sqlalchemy.engine import Engine

from ..config import Settings


def make_engine(settings: Settings) -> Engine:
    return create_engine(settings.database_url)
