"""The Roadmap page over the real engine API, with `graph-store` stubbed."""
from dataclasses import replace
from datetime import date
from pathlib import Path
from urllib.parse import parse_qs

import pytest
from fastapi.testclient import TestClient
from sqlmodel import SQLModel
from streamlit.testing.v1 import AppTest

import roadmap_stub as stub
from helpers import happy_runner, make_target_repo, settings_for
from openspec_ui.api import create_app
from openspec_ui.db.repository import SqlRepository
from openspec_ui.db.session import make_engine
from openspec_ui.engine import Engine
from openspec_ui.ui.client import ApiClient

APP = str(Path(__file__).parents[1] / "src" / "openspec_ui" / "ui" / "app.py")


@pytest.fixture
def base(tmp_path):
    folder = tmp_path / "stores"
    folder.mkdir()
    stub.make_store(folder)
    return folder


@pytest.fixture
def client(tmp_path, base, monkeypatch):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    stub.script(bin_dir / "openspec", stub.OPENSPEC.format(python="/usr/bin/env python3", root=str(base / "demo")))
    target = make_target_repo(tmp_path)
    monkeypatch.setenv("PATH", f"{bin_dir}:/usr/bin:/bin")
    settings = replace(settings_for(tmp_path, target), graph_store_binary=stub.graph_store(base))
    db = make_engine(settings)
    SQLModel.metadata.create_all(db)
    with TestClient(create_app(Engine(SqlRepository(db), settings, happy_runner))) as http:
        yield ApiClient("http://engine.test", http=http)


def page(client, repo="demo") -> AppTest:
    at = AppTest.from_file(APP, default_timeout=30)
    at.session_state["_client"] = client
    at.run()
    at.switch_page("roadmap_page.py").run()
    if repo:
        at.selectbox(key="roadmap_repo").set_value(repo).run()
    assert not at.exception, at.exception
    return at


def all_text(at) -> str:
    kinds = ("markdown", "caption", "error", "success", "info", "warning", "subheader", "header")
    return " | ".join(str(getattr(e, "value", "")) for kind in kinds for e in getattr(at, kind))


def rows(at) -> list[dict]:
    return [row for table in at.dataframe for row in table.value.to_dict("records")]


def refresh(at) -> AppTest:
    return at.button(key="roadmap_refresh").click().run()


def snapshot(at, name) -> AppTest:
    at.text_input(key="roadmap_snapshot_name").input(name)
    return at.button(key="roadmap_snapshot").click().run()


def target(base) -> Path:
    return base / "demo" / "openspec" / "roadmap.graph.yaml"


# --- picker, not generated, errors

def test_the_target_repo_is_selected_first(client, tmp_path):
    at = page(client, repo=None)
    assert at.selectbox(key="roadmap_repo").value == str((tmp_path / "target").resolve())


def test_not_generated_points_to_refresh_and_writes_nothing(client, base):
    at = page(client)
    assert "No roadmap yet" in all_text(at) and "Refresh" in all_text(at)
    assert not target(base).exists()


def test_refresh_shows_the_roadmap_and_its_update_time(client, base):
    at = refresh(page(client))
    assert target(base).exists() and "Updated" in all_text(at) and str(target(base)) in all_text(at)


def test_a_local_path_can_be_entered(client, base):
    at = page(client, repo=None)
    at.selectbox(key="roadmap_repo").set_value("__path__").run()
    assert "Enter the path" in all_text(at)
    at.text_input(key="roadmap_path").input(str(base / "demo")).run()
    assert "No roadmap yet" in all_text(at)


def test_a_failure_is_shown_and_the_previous_roadmap_stays(client, base):
    at = refresh(page(client))
    (base / "demo" / "openspec" / "milestones.yaml").write_text("milestones: [{id: a}, {id: a}]\n")
    at = refresh(at)
    assert "repeated milestone id" in all_text(at) and "Updated" in all_text(at)


# --- content

def test_milestones_show_progress_states_and_remaining_work(client, base):
    (base / "demo" / "openspec" / "milestones.yaml").write_text(stub.PLAN)
    at = refresh(page(client))
    text = all_text(at)
    assert [s.value for s in at.main.subheader][:2] == ["mvp-1", "mvp-2"]
    assert "Say hello" in text and "Must: 0 of 1 done" in text and "Remaining must: 1 S" in text
    assert "Remaining optional: 1 unsized" in text
    found = {r["Item"]: r for r in rows(at) if "Item" in r}
    assert (found["add-x"]["Priority"], found["add-x"]["State"], found["add-x"]["Tasks"], found["add-x"]["Size"]) == (
        "must", "ready to archive (not done)", "1/1", "S")
    assert found["add-y"]["State"] == "planned" and found["add-z"]["Priority"] == "optional"


def test_unassigned_work_is_shown_without_a_plan(client, base):
    at = refresh(page(client))
    assert "openspec/milestones.yaml" in all_text(at)
    assert [r["Item"] for r in rows(at)] == ["add-x"]


# --- browsing specs and changes

def links(block) -> list:
    """The page links of a part of the page, as protos (AppTest cannot click them)."""
    return [e.proto for e in block.get("page_link")]


def follow(at, link) -> AppTest:
    at.query_params.clear()
    at.query_params.update(parse_qs(link.query_string))
    at.run()
    assert not at.exception, at.exception
    return at


def view(at, name) -> AppTest:
    return follow(at, next(p for p in links(at.sidebar) if parse_qs(p.query_string)["view"] == [name]))


def entry(at, name) -> AppTest:
    return follow(at, next(p for p in links(at.main) if parse_qs(p.query_string)["item"] == [name]))


def test_the_controls_are_in_the_sidebar(client):
    at = page(client)
    assert [s.value for s in at.sidebar.subheader] == ["Roadmap"] and not at.title
    assert [p.label for p in links(at.sidebar)] == [":primary[**Milestones**]", "Specs", "Changes"]
    assert parse_qs(links(at.sidebar)[1].query_string) == {"repo": ["demo"], "view": ["specs"]}


def test_a_change_shows_its_documents_in_tabs(client, base):
    changes = base / "demo" / "openspec" / "changes"
    (changes / "add-x" / "proposal.md").write_text("Because greetings matter.")
    (base / "demo" / "openspec" / "milestones.yaml").write_text(stub.PLAN)
    at = view(refresh(page(client)), "changes")
    assert [p.label for p in links(at.main)] == ["\U0001F4E6 :primary[**add-x**]", "\U0001F5D3\ufe0f add-y", "\U0001F5D3\ufe0f add-z"]
    assert [t.label for t in at.tabs] == ["proposal", "design", "tasks", "specs/greeting"]
    assert "Because greetings matter." in all_text(at) and "Not written yet." in all_text(at)
    at = entry(at, "add-y")
    assert at.query_params["item"] == "add-y" and at.query_params["repo"] == "demo"
    assert "has not been created yet" in all_text(at) and not at.tabs


def test_a_spec_shows_its_text(client, base):
    spec = base / "demo" / "openspec" / "specs" / "audit"
    spec.mkdir(parents=True)
    (spec / "spec.md").write_text("Every decision is recorded.")
    at = view(refresh(page(client)), "specs")
    assert [p.label for p in links(at.main)] == ["\u2705 :primary[**audit**]", "\U0001F4DD greeting"]
    assert "Every decision is recorded." in all_text(at)
    at = entry(at, "greeting")
    assert [t.label for t in at.tabs] == ["delta from add-x"] and "ADDED Requirements" in all_text(at)


@pytest.mark.parametrize("as_path", [False, True])
def test_a_bookmarked_link_opens_the_same_entry(client, base, as_path):
    refresh(page(client))
    repo = str(base / "demo") if as_path else "demo"
    at = AppTest.from_file(APP, default_timeout=30)
    at.session_state["_client"] = client
    at.run()
    at.query_params.update({"repo": repo, "view": "specs", "item": "greeting"})
    at.switch_page("roadmap_page.py").run()
    assert not at.exception, at.exception
    assert at.selectbox(key="roadmap_repo").value == ("__path__" if as_path else "demo")
    assert "greeting" in [s.value for s in at.main.subheader]


# --- snapshots

def test_snapshot_says_where_it_was_saved(client, base):
    at = snapshot(page(client), "mvp-1")
    copy = base / "demo" / "openspec" / "roadmaps" / f"{date.today().isoformat()}-mvp-1.graph.yaml"
    assert copy.is_file() and str(copy) in " ".join(s.value for s in at.success) and "Updated" in all_text(at)


@pytest.mark.parametrize("name, reason", [("", "Enter a snapshot name"), ("Bad Name", "kebab-case")])
def test_a_refused_snapshot_shows_the_reason(client, base, name, reason):
    at = snapshot(page(client), name)
    assert reason in " ".join(e.value for e in at.error) and not at.success
    assert not (base / "demo" / "openspec" / "roadmaps").exists()
