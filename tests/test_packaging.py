"""What a package built from this folder promises (package-openspec-console)."""
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
META = tomllib.loads((ROOT / "pyproject.toml").read_text())["project"]


def names(requirements):
    import re
    return {re.split(r"[<>=@ \[]", r.strip())[0] for r in requirements}


def test_the_name_command_and_metadata():
    assert META["name"] == "openspec-console"
    assert META["scripts"] == {"openspec-console": "openspec_ui.cli:main"}  # no `openspec-ui` command: another project owns it
    assert META["readme"] == "README.md" and META["license"] == {"file": "LICENSE"}
    assert {"Homepage", "Repository", "Issues"} <= set(META["urls"])
    assert (ROOT / "LICENSE").is_file()


def test_the_pages_and_the_store_command_are_ordinary_dependencies():
    deps = META["dependencies"]
    assert {"streamlit", "httpx", "openspec-store", "zinet", "alembic"} <= names(deps)
    assert not [d for d in deps if "git+" in d or " @ " in d], "an index release cannot depend on a direct reference"
    assert any(d.replace(" ", "").startswith("openspec-store>=") for d in deps)


def test_the_old_ui_extra_still_installs():
    assert META["optional-dependencies"]["ui"] == []
