from alembic import context
from sqlalchemy import create_engine
from sqlmodel import SQLModel

import openspec_ui.db.models  # noqa: F401  (register tables)
from openspec_ui.config import load_settings
from openspec_ui.db.session import ensure_folder

target_metadata = SQLModel.metadata


def _url() -> str:
    # A caller (tests) may set sqlalchemy.url explicitly; otherwise use config.
    return context.config.get_main_option("sqlalchemy.url") or load_settings().database_url


def run_migrations_offline() -> None:
    context.configure(url=_url(), target_metadata=target_metadata, literal_binds=True)
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    ensure_folder(_url())
    engine = create_engine(_url())
    with engine.connect() as connection:
        context.configure(connection=connection, target_metadata=target_metadata)
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
