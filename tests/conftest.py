import pytest
from sqlmodel import SQLModel

from openspec_ui.config import Settings
from openspec_ui.db import models  # noqa: F401
from openspec_ui.db.repository import SqlRepository
from openspec_ui.db.session import make_engine


@pytest.fixture
def repo(tmp_path):
    engine = make_engine(Settings(database_url=f"sqlite:///{tmp_path / 'test.db'}"))
    SQLModel.metadata.create_all(engine)
    return SqlRepository(engine)
