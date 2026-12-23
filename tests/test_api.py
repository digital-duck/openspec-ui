from fastapi.testclient import TestClient
from sqlmodel import SQLModel

from helpers import settings_for
from openspec_ui.api import create_app
from openspec_ui.config import Settings
from openspec_ui.db.repository import SqlRepository
from openspec_ui.db.session import make_engine


def test_the_run_and_gate_routes_return_404(tmp_path):
    settings = settings_for(tmp_path)
    db = make_engine(settings); SQLModel.metadata.create_all(db)
    with TestClient(create_app(SqlRepository(db), settings)) as c:
        assert c.get("/runs").status_code == 404
        assert c.post("/runs", json={"change_name": "x"}).status_code in (404, 405)
        assert c.get("/runs/abc/gate").status_code == 404
        assert c.get("/log/sessions").status_code == 200  # what is left still answers


def test_loopback_default():
    assert Settings().bind_host == "127.0.0.1"
