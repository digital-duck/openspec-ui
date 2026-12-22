import pytest
from sqlmodel import SQLModel

from openspec_ui import api
from openspec_ui.config import Settings
from openspec_ui.db import models  # noqa: F401
from openspec_ui.db.repository import SqlRepository
from openspec_ui.db.session import make_engine


@pytest.fixture(autouse=True)
def test_hosts(monkeypatch):
    """The test client calls the engine by a name that is not this machine's."""
    monkeypatch.setattr(api, "LOCAL_HOSTS", {*api.LOCAL_HOSTS, "testserver", "engine.test"})


@pytest.fixture
def repo(tmp_path):
    engine = make_engine(Settings(database_url=f"sqlite:///{tmp_path / 'test.db'}"))
    SQLModel.metadata.create_all(engine)
    return SqlRepository(engine)
