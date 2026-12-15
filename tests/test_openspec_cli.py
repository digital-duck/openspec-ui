import json
import shutil
from pathlib import Path

import pytest

from openspec_ui.openspec_cli import OpenSpecError, change_exists, change_status, new_change, parse_status

pytestmark = pytest.mark.skipif(shutil.which("openspec") is None, reason="openspec CLI not installed")


@pytest.fixture
def os_repo(tmp_path):
    (tmp_path / "openspec" / "changes").mkdir(parents=True)
    (tmp_path / "openspec" / "specs").mkdir()
    (tmp_path / "openspec" / "config.yaml").write_text("schema: spec-driven\n")
    return tmp_path


def test_new_change_and_status_derive_next_artifact(os_repo):
    new_change(os_repo, "demo-x")
    st = change_status(os_repo, "demo-x")
    assert st.schema_name == "spec-driven"
    assert st.ready() == ["proposal"]
    assert not st.is_planning_complete

    (st.change_root / "proposal.md").write_text("# Proposal\n")
    st = change_status(os_repo, "demo-x")
    assert st.done() == ["proposal"]
    assert st.ready() == ["specs", "design"]  # schema order; both unlocked by the proposal


def test_unknown_or_duplicate_change_raises(os_repo):
    assert not change_exists(os_repo, "nope")
    new_change(os_repo, "demo-x")
    assert change_exists(os_repo, "demo-x")
    with pytest.raises(OpenSpecError):
        new_change(os_repo, "demo-x")
    with pytest.raises(OpenSpecError):
        change_status(os_repo, "nope")


def test_invalid_change_name_rejected_before_calling_cli(os_repo):
    with pytest.raises(OpenSpecError):
        new_change(os_repo, "Bad Name; rm -rf")


def test_missing_binary(os_repo):
    with pytest.raises(OpenSpecError):
        change_status(os_repo, "x", binary="definitely-not-openspec")


def test_parse_status_rejects_garbage():
    with pytest.raises(OpenSpecError):
        parse_status("not json")
    with pytest.raises(OpenSpecError):
        parse_status(json.dumps({"changeName": "x"}))
