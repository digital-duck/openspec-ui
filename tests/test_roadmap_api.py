"""Roadmap routes: the engine runs `graph-store` (stubbed) and returns zinet's view of the file."""
from dataclasses import replace
from datetime import date
from pathlib import Path

import sys

import pytest
from fastapi.testclient import TestClient
from sqlmodel import SQLModel

import roadmap_stub as stub
from helpers import settings_for
from openspec_ui.api import create_app
from openspec_ui.config import load_settings
from openspec_ui.db.repository import SqlRepository
from openspec_ui.db.session import make_engine
from openspec_ui.roadmap import RoadmapError, RoadmapTool


def make_client(tmp_path, binary):
    settings = replace(settings_for(tmp_path), store_command=binary)
    db = make_engine(settings)
    SQLModel.metadata.create_all(db)
    return TestClient(create_app(SqlRepository(db), settings))


@pytest.fixture
def base(tmp_path):
    folder = tmp_path / "stores"
    folder.mkdir()
    stub.make_store(folder)
    return folder


@pytest.fixture
def client(tmp_path, base):
    return make_client(tmp_path, stub.graph_store(base))


def target(base):
    return base / "demo" / "openspec" / "roadmap.graph.yaml"


# --- the command wrapper

def test_binary_setting():
    assert load_settings({"PATH": ""}).store_command in ("openspec-store", str(Path(sys.executable).parent / "openspec-store"))
    assert load_settings({"OPENSPEC_UI_GRAPH_STORE": "/x/graph-store"}).store_command == "/x/graph-store"


def test_missing_command_is_explained(tmp_path):
    with pytest.raises(RoadmapError, match="not found.*OPENSPEC_UI_STORE_COMMAND"):
        RoadmapTool(str(tmp_path / "nope")).read("demo")


def test_command_without_locations_is_explained(tmp_path):
    old = stub.script(tmp_path / "old", "#!/bin/sh\necho \"Error: No such command 'locations'.\" >&2\nexit 2\n")
    with pytest.raises(RoadmapError, match="too old"):
        RoadmapTool(old).read("demo")


def test_a_hung_command_times_out(tmp_path):
    slow = stub.script(tmp_path / "slow", "#!/bin/sh\nexec sleep 5\n")
    with pytest.raises(RoadmapError, match="did not finish"):
        RoadmapTool(slow, timeout=0.2).read("demo")


# --- routes

def test_repos_lists_registered_stores_with_their_code(client, base):
    repos = client.get("/roadmap/repos").json()
    assert [(r["value"], r["path"], r["default"]) for r in repos] == [("demo", str(base / "code"), True), ("nocode", None, False)]


def test_reading_before_generation_writes_nothing(client, base):
    before = sorted(base.rglob("openspec/**/*"))
    body = client.get("/roadmap", params={"repo": "demo"}).json()
    assert body["generated"] is False and body["roadmap"] is None and body["modified_at"] is None
    assert sorted(base.rglob("openspec/**/*")) == before


def test_refresh_generates_and_regenerates(client, base):
    body = client.post("/roadmap/refresh", json={"repo": "demo"}).json()
    assert body["generated"] and body["modified_at"] and body["path"] == str(target(base))
    assert [u["change"] for u in body["roadmap"]["unassigned"]] == ["add-x"]
    (base / "demo" / "openspec" / "milestones.yaml").write_text(stub.PLAN)
    again = client.post("/roadmap/refresh", json={"repo": "demo"}).json()
    assert [m["id"] for m in again["roadmap"]["milestones"]] == ["mvp-1", "mvp-2"]
    assert client.get("/roadmap", params={"repo": "demo"}).json() == again


def test_failures_give_the_reason_and_keep_the_file(tmp_path, client, base):
    assert client.post("/roadmap/refresh", json={"repo": "nope"}).status_code == 422
    client.post("/roadmap/refresh", json={"repo": "demo"})
    old = target(base).read_bytes()
    (base / "demo" / "openspec" / "milestones.yaml").write_text("milestones: [{id: a}, {id: a}]\n")
    r = client.post("/roadmap/refresh", json={"repo": "demo"})
    assert r.status_code == 422 and "repeated milestone id" in r.json()["detail"]
    assert target(base).read_bytes() == old


def test_a_file_that_is_not_a_roadmap_is_reported(client, base):
    target(base).write_text("primitives:\n  - id: a\n")
    r = client.get("/roadmap", params={"repo": "demo"})
    assert r.status_code == 422 and "not a roadmap" in r.json()["detail"]


@pytest.mark.parametrize("repo", ["", "  ", "--help", "-x", "nope", "PATH"])
def test_only_registered_repos_are_accepted(client, base, repo):
    repo = str(base / "demo") if repo == "PATH" else repo  # a path to a real root is refused too
    for r in (client.get("/roadmap", params={"repo": repo}), client.post("/roadmap/refresh", json={"repo": repo}),
              client.post("/roadmap/snapshot", json={"repo": repo, "name": "a"}),
              client.get("/roadmap/document", params={"repo": repo, "kind": "change", "name": "add-x"})):
        assert r.status_code == 422 and "not a registered repo" in r.json()["detail"]
    assert not (base / "calls.log").exists() and not target(base).exists()


def test_snapshot_saves_and_returns_the_refreshed_roadmap(client, base):
    body = client.post("/roadmap/snapshot", json={"repo": "demo", "name": "mvp-1"}).json()
    copy = base / "demo" / "openspec" / "roadmaps" / f"{date.today().isoformat()}-mvp-1.graph.yaml"
    assert body["snapshot"] == str(copy) and copy.is_file() and body["generated"]


@pytest.mark.parametrize("name, reason", [("", "Enter a snapshot name"), ("Bad Name", "kebab-case"), ("-x", "kebab-case")])
def test_a_refused_name_gives_the_reason(client, base, name, reason):
    r = client.post("/roadmap/snapshot", json={"repo": "demo", "name": name})
    assert r.status_code == 422 and reason in r.json()["detail"]
    assert not (base / "demo" / "openspec" / "roadmaps").exists()


def test_an_existing_snapshot_is_reported_and_unchanged(client, base):
    first = client.post("/roadmap/snapshot", json={"repo": "demo", "name": "a"}).json()["snapshot"]
    old = open(first, "rb").read()
    r = client.post("/roadmap/snapshot", json={"repo": "demo", "name": "a"})
    assert r.status_code == 422 and "already exists" in r.json()["detail"] and open(first, "rb").read() == old


# --- documents

def document(client, kind, name):
    return client.get("/roadmap/document", params={"repo": "demo", "kind": kind, "name": name})


def add_documents(base):
    openspec = base / "demo" / "openspec"
    (openspec / "changes" / "add-x" / "proposal.md").write_text("# Why\n")
    (openspec / "specs" / "audit").mkdir(parents=True)
    (openspec / "specs" / "audit" / "spec.md").write_text("# audit\n")


def test_the_view_lists_every_change(client, base):
    (base / "demo" / "openspec" / "milestones.yaml").write_text(stub.PLAN)
    changes = client.post("/roadmap/refresh", json={"repo": "demo"}).json()["roadmap"]["changes"]
    assert [(c["change"], c["state"], c["milestone"]) for c in changes] == [
        ("add-x", "complete", "mvp-1"), ("add-y", "planned", "mvp-2"), ("add-z", "planned", "mvp-2")]


def test_change_and_spec_documents(client, base):
    add_documents(base)
    client.post("/roadmap/refresh", json={"repo": "demo"})
    change = document(client, "change", "add-x").json()["documents"]
    assert [(d["label"], d["text"]) for d in change] == [
        ("proposal", "# Why\n"), ("tasks", "- [x] one\n"), ("specs/greeting", "## ADDED Requirements\n")]
    published = document(client, "spec", "audit").json()["documents"]
    assert [(d["label"], d["text"]) for d in published] == [("spec", "# audit\n")]
    draft = document(client, "spec", "greeting").json()["documents"]
    assert [d["label"] for d in draft] == ["delta from add-x"]


def test_a_moved_document_is_marked_and_nothing_is_written(client, base):
    add_documents(base)
    client.post("/roadmap/refresh", json={"repo": "demo"})
    before = target(base).read_bytes()
    (base / "demo" / "openspec" / "changes" / "add-x" / "proposal.md").unlink()
    first = document(client, "change", "add-x").json()["documents"][0]
    assert first["label"] == "proposal" and first["text"] is None
    assert target(base).read_bytes() == before


def test_unknown_names_and_no_roadmap(client, base):
    assert document(client, "change", "add-x").status_code == 422  # not generated
    client.post("/roadmap/refresh", json={"repo": "demo"})
    assert document(client, "change", "nope").status_code == 422
    assert document(client, "milestone", "add-x").status_code == 422


@pytest.mark.parametrize("path", ["../../secret.md", "/etc/hostname", "config.yaml"])
def test_only_markdown_inside_openspec_is_served(client, base, path):
    (base / "secret.md").write_text("LEAKED-CONTENT")
    (base / "demo" / "openspec" / "config.yaml").write_text("LEAKED-CONTENT")
    target(base).write_text(
        f'primitives:\n  - id: "doc:a/proposal"\n    meta: {{path: "{path}"}}\n'
        'concepts:\n  - id: "change:a"\n    deps: ["doc:a/proposal"]\n    meta: {kind: change, state: active}\n')
    r = document(client, "change", "a")
    assert r.status_code == 422 and "LEAKED-CONTENT" not in r.text


# --- which store command and checkout (OPENSPEC_UI_STORE_COMMAND, OPENSPEC_UI_STORE_DIR)

def test_store_command_and_dir_settings():
    plain = load_settings({})
    assert plain.store_command.endswith("openspec-store") and plain.store_dirs == ()  # nothing set: behaves as before
    s = load_settings({"OPENSPEC_UI_STORE_COMMAND": "openspec-store", "OPENSPEC_UI_STORE_DIR": "~/openspec/graph-store"})
    assert s.store_command == "openspec-store"
    assert len(s.store_dirs) == 1 and str(s.store_dirs[0]).endswith("openspec/graph-store") and not str(s.store_dirs[0]).startswith("~")


def test_old_variable_is_a_fallback_and_the_new_one_wins():
    assert load_settings({"OPENSPEC_UI_GRAPH_STORE": "old-cmd"}).store_command == "old-cmd"
    both = {"OPENSPEC_UI_GRAPH_STORE": "old-cmd", "OPENSPEC_UI_STORE_COMMAND": "new-cmd"}
    assert load_settings(both).store_command == "new-cmd"
    assert load_settings({"OPENSPEC_UI_STORE_COMMAND": "  ", "OPENSPEC_UI_GRAPH_STORE": "old-cmd"}).store_command == "old-cmd"
    assert load_settings({"OPENSPEC_UI_STORE_DIR": " "}).store_dirs == ()  # blank is unset


def test_store_dir_is_passed_to_locations_only_when_set(base, tmp_path):
    binary = stub.graph_store(base)
    RoadmapTool(binary).stores()
    assert (base / "locations.args").read_text() == "--json"
    checkout = tmp_path / "checkout"
    checkout.mkdir()
    RoadmapTool(binary, store_dir=checkout).stores()
    assert (base / "locations.args").read_text() == f"--json --store {checkout}"


def test_store_dir_that_is_not_a_folder_names_the_setting(base, tmp_path):
    tool = RoadmapTool(stub.graph_store(base), store_dir=tmp_path / "nope")
    with pytest.raises(RoadmapError, match="OPENSPEC_UI_STORE_DIR.*not a folder"):
        tool.stores()


def test_the_name_in_messages_is_the_command_not_its_path(base):
    tool = RoadmapTool(stub.graph_store(base))  # a path ending in `graph-store`
    assert tool.name == "graph-store"
    with pytest.raises(RoadmapError, match="register it with `graph-store register <folder>`"):
        tool.store("nope")
    renamed = base / "openspec-store"
    renamed.write_text(open(stub.graph_store(base)).read())
    renamed.chmod(0o755)
    other = RoadmapTool(str(renamed))
    assert other.name == "openspec-store"
    with pytest.raises(RoadmapError, match="register it with `openspec-store register <folder>`"):
        other.store("nope")


def test_missing_command_names_both_settings_for_the_command(tmp_path):
    with pytest.raises(RoadmapError, match="OPENSPEC_UI_STORE_COMMAND"):
        RoadmapTool(str(tmp_path / "absent")).stores()


def test_api_reports_the_tool_and_checkout(client, base):
    assert client.get("/roadmap/tool").json() == {"command": stub.graph_store(base), "name": "graph-store", "store_dirs": [], "version": None}
    store = client.get("/settings").json()["store"]
    assert store["name"] == "graph-store" and store["version"] == "graph-store-stub 9.9" and store["store_dirs"] == []


def test_api_passes_the_configured_checkout(tmp_path, base):
    checkout = tmp_path / "co"
    checkout.mkdir()
    settings = replace(settings_for(tmp_path), store_command=stub.graph_store(base), store_dirs=(checkout,))
    db = make_engine(settings)
    SQLModel.metadata.create_all(db)
    api = TestClient(create_app(SqlRepository(db), settings))
    assert [r["value"] for r in api.get("/roadmap/repos").json()] == ["demo", "nocode"]
    assert (base / "locations.args").read_text() == f"--json --store {checkout}"
    assert api.get("/roadmap/tool").json()["store_dirs"] == [str(checkout)]


# --- several checkouts (read-several-checkouts)

def test_store_dir_list_is_split_on_the_path_separator_and_deduplicated(tmp_path):
    import os
    a, b = tmp_path / "a", tmp_path / "b"
    a.mkdir(), b.mkdir()
    sep = os.pathsep
    assert load_settings({"OPENSPEC_UI_STORE_DIR": f"{a}{sep}{b}"}).store_dirs == (a, b)
    assert load_settings({"OPENSPEC_UI_STORE_DIR": f"{a}{sep}{b}{sep}"}).store_dirs == (a, b)  # trailing separator
    assert load_settings({"OPENSPEC_UI_STORE_DIR": f"{a}{sep}{a}/../a"}).store_dirs == (a,)  # same folder, another spelling


def _two_answers(code_in_a=None, code_in_b=None):
    """`locations` answers of checkouts a and b: `zinet` held by b, `ui` held by a."""
    def entry(i, held, code):
        return {"id": i, "store": f"/co/{held}/{i}", "path": code, "missing": False, "url": None}
    def answer(code_zinet, code_ui):
        return [entry("ui", "a", code_ui), entry("zinet", "b", code_zinet)]
    return [(Path("/co/a"), answer(code_in_a and "/code/zinet", "/code/ui")), (Path("/co/b"), answer(code_in_b and "/code/zinet", None))]


def test_each_repo_takes_the_record_of_the_checkout_that_holds_it():
    merged = {r["id"]: r for r in RoadmapTool._merged(_two_answers(code_in_b=True))}
    assert merged["zinet"]["path"] == "/code/zinet" and merged["ui"]["path"] == "/code/ui"
    assert merged["zinet"]["checkout"] == "/co/b" and merged["zinet"]["checkout_name"] == "b"
    assert merged["ui"]["checkout_name"] == "a"
    assert len(merged) == 2


def test_the_first_checkout_with_a_record_is_the_fallback():
    merged = {r["id"]: r for r in RoadmapTool._merged(_two_answers(code_in_a=True))}  # held by b, recorded only in a
    assert merged["zinet"]["path"] == "/code/zinet"


def test_nobody_records_the_code_folder():
    merged = {r["id"]: r for r in RoadmapTool._merged(_two_answers())}
    assert merged["zinet"]["path"] is None


def test_a_store_held_outside_the_configured_checkouts_is_still_listed():
    merged = RoadmapTool._merged([(Path("/co/a"), [{"id": "x", "store": "/elsewhere/x", "path": "/c/x", "missing": False, "url": None}])])
    assert merged[0]["checkout"] == "/elsewhere" and merged[0]["path"] == "/c/x"


def test_the_command_runs_once_per_checkout_in_order(base, tmp_path):
    a, b = tmp_path / "a", tmp_path / "b"
    a.mkdir(), b.mkdir()
    binary = stub.graph_store(base)
    tool = RoadmapTool(binary, store_dir=[a, b, a])
    repos = tool.repos()
    assert [r["value"] for r in repos] == ["demo", "nocode"]  # each repo once
    assert all(r["checkout"] == str(base) and r["checkout_name"] == base.name for r in repos)
    assert (base / "locations.args").read_text() == f"--json --store {b}"  # the last call made
    assert tool.info()["store_dirs"] == [str(a), str(b)]


def test_any_entry_that_is_not_a_folder_is_refused_naming_it(base, tmp_path):
    a = tmp_path / "a"
    a.mkdir()
    tool = RoadmapTool(stub.graph_store(base), store_dir=[a, tmp_path / "nope"])
    with pytest.raises(RoadmapError, match=r"OPENSPEC_UI_STORE_DIR.*nope.*not a folder"):
        tool.stores()


def test_the_readme_example_names_two_checkouts():
    import re
    from pathlib import Path as P
    readme = (P(__file__).parent.parent / "docs" / "DEV" / "console-design.md").read_text()  # where the example lives
    line = re.search(r"export OPENSPEC_UI_STORE_DIR=(\S+:\S+)", readme).group(1)
    assert len(load_settings({"OPENSPEC_UI_STORE_DIR": line}).store_dirs) == 2


# --- the default command is openspec-store, found where the Console was installed (default-to-openspec-store)

def _tool(folder: Path) -> Path:
    folder.mkdir(exist_ok=True)
    path = folder / "openspec-store"
    path.write_text("#!/bin/sh\n")
    path.chmod(0o755)
    return path


@pytest.fixture
def beside(tmp_path, monkeypatch):
    """The folder `find_default_command` looks in after PATH, made empty."""
    import openspec_ui.config as config
    folder = tmp_path / "pybin"
    folder.mkdir()
    monkeypatch.setattr(config, "BESIDE_INTERPRETER", folder)
    return folder


def test_default_command_on_the_path(tmp_path, beside):
    on_path = _tool(tmp_path / "bin")
    s = load_settings({"PATH": str(on_path.parent)})
    assert s.store_command == str(on_path) and s.store_command_is_default


def test_default_command_beside_the_interpreter_when_not_on_the_path(tmp_path, beside):
    here = _tool(beside)
    assert load_settings({"PATH": ""}).store_command == str(here)


def test_default_command_nowhere_is_the_bare_name(beside):
    assert load_settings({"PATH": ""}).store_command == "openspec-store"


def test_a_configured_command_is_used_as_written_with_no_search(tmp_path, beside):
    _tool(beside)
    s = load_settings({"PATH": "", "OPENSPEC_UI_STORE_COMMAND": "graph-store"})
    assert s.store_command == "graph-store" and not s.store_command_is_default
    assert load_settings({"OPENSPEC_UI_STORE_COMMAND": "/x/y"}).store_command == "/x/y"


def test_missing_default_command_says_it_is_a_dependency(tmp_path):
    with pytest.raises(RoadmapError, match="dependency of the Console.*pip install"):
        RoadmapTool(str(tmp_path / "absent"), default=True).stores()
    with pytest.raises(RoadmapError, match="OPENSPEC_UI_STORE_COMMAND") as e:
        RoadmapTool(str(tmp_path / "absent")).stores()
    assert "dependency" not in str(e.value)


def test_the_package_declares_openspec_store_as_a_dependency():
    import re
    text = (Path(__file__).parent.parent / "pyproject.toml").read_text()
    deps = re.search(r"dependencies = \[(.*?)\n\]", text, re.S).group(1)
    assert '"openspec-store' in deps
