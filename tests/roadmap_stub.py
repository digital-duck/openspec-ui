"""Stand-ins for the `graph-store` and `openspec` commands, built on zinet, for the roadmap tests."""
import json
import os
import sys
from pathlib import Path

GRAPH_STORE = '''#!{python}
import re, sys
from datetime import date
from pathlib import Path
from zinet.openspec.roadmap import roadmap_text

base = Path({base!r})
if sys.argv[1] == "--version":
    print("graph-store-stub 9.9"); sys.exit(0)
if sys.argv[1] == "locations":  # registered: `demo` with code in <base>/code, and `nocode` without
    import json
    (base / "locations.args").write_text(" ".join(sys.argv[2:]))
    code = base / "code"
    if (base / "code.path").is_file():  # a clone made elsewhere
        code = Path((base / "code.path").read_text())
    added = base / "added.txt"  # repos registered after the test began
    extra = [{"id": n, "store": str(base / n), "path": None, "missing": False, "url": None}
             for n in (added.read_text().split() if added.is_file() else [])]
    if (base / "co2.on").is_file():  # a second checkout, <base>/co2, that holds `zinet`; each records only the code it holds
        asked = sys.argv[sys.argv.index("--store") + 1] if "--store" in sys.argv else None
        mine = {"demo": asked in (None, str(base)), "zinet": asked in (None, str(base / "co2"))}
        print(json.dumps({"stores": [
            {"id": "demo", "store": str(base / "demo"), "path": str(code) if mine["demo"] else None, "missing": False, "url": None},
            {"id": "zinet", "store": str(base / "co2" / "zinet"), "path": str(base / "zcode") if mine["zinet"] else None,
             "missing": False, "url": None}]}))
        sys.exit(0)
    print(json.dumps({"stores": extra + [
        {"id": "demo", "store": str(base / "demo"), "path": str(code), "missing": not code.is_dir(), "url": None},
        {"id": "nocode", "store": str(base / "nocode"), "path": None, "missing": False, "url": None}]}))
    sys.exit(0)
(base / "calls.log").open("a").write(" ".join(sys.argv[1:]) + "\\n")
opts = dict(a.split("=", 1) if "=" in a else (a, "") for a in sys.argv[2:])
repo = opts["--repo"]
root = base / repo
if not (root / "openspec").is_dir():
    sys.exit("Error: no OpenSpec root for " + repr(repo))
target = root / "openspec" / "roadmap.graph.yaml"
if "--print-path" in opts:
    print(target); sys.exit(0)
name = opts.get("--snapshot")
if name is not None:
    if not re.fullmatch(r"[a-z0-9]+(-[a-z0-9]+)*", name):
        sys.exit("Error: snapshot name " + repr(name) + " must be kebab-case")
    copy = root / "openspec" / "roadmaps" / (date.today().isoformat() + "-" + name + ".graph.yaml")
    if copy.exists():
        sys.exit("Error: snapshot " + str(copy) + " already exists")
try:
    text, _ = roadmap_text(root)
except ValueError as e:
    sys.exit("Error: " + str(e))
target.write_text(text)
print("wrote " + str(target))
if name is not None:
    copy.parent.mkdir(exist_ok=True); copy.write_text(text); print("snapshot " + str(copy))
'''

def script(path: Path, text: str) -> str:
    path.write_text(text)
    path.chmod(0o755)
    return str(path)


def graph_store(base: Path) -> str:
    return script(base / "graph-store", GRAPH_STORE.replace("{python}", sys.executable).replace("{base!r}", repr(str(base))))


def make_store(base: Path, name: str = "demo") -> Path:
    """A root with one change complete but not archived, and the folder its code is in."""
    (base / "code").mkdir(exist_ok=True)
    change = base / name / "openspec" / "changes" / "add-x"
    change.mkdir(parents=True)
    (change / "tasks.md").write_text("- [x] one\n")
    (change / "specs" / "greeting").mkdir(parents=True)
    (change / "specs" / "greeting" / "spec.md").write_text("## ADDED Requirements\n")
    return base / name


PLAN = """
milestones:
  - id: mvp-1
    goal: Say hello
    must: [{change: add-x, size: S}]
  - id: mvp-2
    must: [{change: add-y, size: M}]
    optional: [add-z]
"""
