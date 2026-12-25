"""Opt-in regression through the real store tool and checkouts, with `zinet` (a public store) as the subject.

Run: OPENSPEC_UI_REGRESSION=1 pytest -m regression
Reads only: it never refreshes a roadmap, sends a chat message or starts an agent, so it writes nothing and costs nothing.
Set OPENSPEC_UI_STORE_COMMAND and OPENSPEC_UI_STORE_DIR (both checkouts, separated by `:`) as for the engine.
"""
import os
import shutil
from dataclasses import replace
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlmodel import SQLModel
from streamlit.testing.v1 import AppTest

from helpers import settings_for
from openspec_ui.api import create_app
from openspec_ui.config import load_settings
from openspec_ui.db.repository import SqlRepository
from openspec_ui.db.session import make_engine
from openspec_ui.ui.client import ApiClient

APP = str(Path(__file__).parents[1] / "src" / "openspec_ui" / "ui" / "app.py")
pytestmark = [pytest.mark.regression,
              pytest.mark.skipif(os.environ.get("OPENSPEC_UI_REGRESSION") != "1", reason="set OPENSPEC_UI_REGRESSION=1 to run against the real tool")]


@pytest.fixture
def real(tmp_path):
    env = load_settings()
    command = shutil.which(env.store_command) or (env.store_command if Path(env.store_command).is_file() else None)
    if not command:
        pytest.fail(f"`{env.store_command}` not found: install it, or set OPENSPEC_UI_STORE_COMMAND to its name or path")
    if len(env.store_dirs) < 2:
        pytest.fail("name both checkouts in OPENSPEC_UI_STORE_DIR (graph-store:openspec-store); zinet is held by the public one")
    settings = replace(settings_for(tmp_path), store_command=command, store_dirs=env.store_dirs)
    db = make_engine(settings)
    SQLModel.metadata.create_all(db)
    with TestClient(create_app(SqlRepository(db), settings)) as http:
        yield ApiClient("http://engine.test", http=http)


def zinet(client) -> dict:
    found = next((r for r in client.roadmap_repos(fresh=True) if r["value"] == "zinet"), None)
    if found is None:
        pytest.fail("`zinet` is not registered: run `openspec-store register` for it (or `openspec store list`)")
    return found


def test_zinet_is_listed_with_its_checkout_and_code_folder(real):
    repo = zinet(real)
    assert repo["checkout_name"] == "openspec-store"
    assert repo["path"] and not repo["missing"], "the code folder of zinet is not recorded in the public checkout"


def test_zinet_roadmap_is_readable_without_writing(real):
    data = real.roadmap("zinet")
    assert data["generated"] in (True, False)
    if data["generated"]:
        specs = data["roadmap"]["specs"]
        assert len(specs) >= 3  # a lower bound: zinet may grow
        first = specs[0]
        assert real.roadmap_document("zinet", "spec", first["name"] if "name" in first else first["id"])["documents"]


def test_the_console_picks_the_store_then_zinet(real):
    zinet(real)
    at = AppTest.from_file(APP, default_timeout=60)
    at.session_state["_client"] = real
    at.run()
    assert not at.exception, at.exception
    stores = at.selectbox(key="roadmap_store")
    assert "openspec-store" in stores.options
    stores.set_value(_checkout_of("zinet", real)).run()
    assert not at.exception, at.exception
    assert "zinet" in at.selectbox(key="roadmap_repo").options
    at.selectbox(key="roadmap_repo").set_value("zinet").run()
    assert not at.exception, at.exception


def _checkout_of(repo: str, client) -> str:
    return next(r["checkout"] for r in client.roadmap_repos() if r["value"] == repo)
