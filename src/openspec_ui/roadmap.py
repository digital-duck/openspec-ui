"""Roadmaps of OpenSpec repos, through the `graph-store roadmap` command.

The command owns repo resolution, generation, snapshots and every rule about them; zinet loads the file it writes. Nothing
about a roadmap is stored in the database: `milestones.yaml`, `roadmap.graph.yaml` and snapshots are files in the repo's
OpenSpec root.
"""

from __future__ import annotations

import json
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from zinet import load_graph
from zinet.openspec.roadmap import load_roadmap

REQUIRES = "the Roadmap page needs `graph-store` with the `roadmap` command (set OPENSPEC_UI_GRAPH_STORE to its path)"


class RoadmapError(RuntimeError):
    """A roadmap request failed; the message is safe to show."""


def _changes(graph) -> list[dict[str, Any]]:
    """Every change in the graph, planned ones included, in the graph's order."""
    return [{"change": n.id.removeprefix("change:"), "state": n.meta["state"],
             "tasks": n.meta.get("tasks", {"done": 0, "total": 0}), "milestone": n.meta.get("milestone")}
            for n in graph.concepts if n.meta.get("kind") == "change"]


def _markdown(base: Path, relative: str) -> str | None:
    """A file under `openspec/`. The roadmap is a file anyone can edit, so its paths are not trusted."""
    path = (base / relative).resolve()
    if path.suffix != ".md" or not path.is_relative_to(base):
        raise RoadmapError(f"refusing to read {relative!r}: only markdown inside openspec/ is served")
    try:
        return path.read_text(encoding="utf-8", errors="replace") if path.is_file() else None
    except OSError as e:
        raise RoadmapError(f"cannot read {relative!r}: {e}") from None


class RoadmapTool:
    def __init__(self, binary: str = "graph-store", openspec: str = "openspec", timeout: float = 60.0) -> None:
        self.binary, self.openspec, self.timeout = binary, openspec, timeout

    def _exec(self, argv: list[str]) -> str:
        try:
            done = subprocess.run(argv, capture_output=True, text=True, timeout=self.timeout)
        except FileNotFoundError:
            raise RoadmapError(f"`{argv[0]}` not found: {REQUIRES}") from None
        except subprocess.TimeoutExpired:
            raise RoadmapError(f"`{argv[0]}` did not finish within {self.timeout:g} seconds") from None
        except OSError as e:
            raise RoadmapError(f"cannot run `{argv[0]}`: {e}") from None
        if done.returncode != 0:
            message = (done.stderr.strip() or done.stdout.strip() or f"exit code {done.returncode}").removeprefix("Error: ")
            if "No such command" in message or "No such option" in message:
                message = f"`{argv[0]}` is too old: {REQUIRES}"
            raise RoadmapError(message)
        return done.stdout

    def _graph_store(self, repo: str, *args: str) -> str:
        if not repo.strip() or repo.startswith("-"):
            raise RoadmapError(f"not a repo: {repo!r}")
        # `--repo=value` keeps a value from ever being read as another option
        return self._exec([self.binary, "roadmap", f"--repo={repo}", *args])

    def repos(self, target_repo: Path) -> list[dict[str, Any]]:
        """The registered stores, then the configured target repo (the default)."""
        try:
            stores = json.loads(self._exec([self.openspec, "store", "list", "--json"]))["stores"]
            found = [{"value": s["id"], "label": s["id"], "default": False} for s in stores]
        except (ValueError, KeyError, TypeError) as e:
            raise RoadmapError(f"unexpected `openspec store list` output: {e}") from None
        target = Path(target_repo).resolve()
        return [*found, {"value": str(target), "label": f"{target.name} (target repo)", "default": True}]

    def read(self, repo: str) -> dict[str, Any]:
        """The existing roadmap, or `generated: False`. Writes nothing."""
        lines = self._graph_store(repo, "--print-path").strip().splitlines()
        if not lines:
            raise RoadmapError(f"`{self.binary}` did not report where the roadmap is")
        path = Path(lines[-1])
        result: dict[str, Any] = {"repo": repo, "path": str(path), "generated": False, "modified_at": None, "roadmap": None}
        if path.is_file():
            try:
                result["roadmap"] = {**load_roadmap(path), "changes": _changes(load_graph(path))}
                modified = path.stat().st_mtime
            except (OSError, ValueError) as e:  # zinet's RoadmapError and load errors are ValueErrors
                raise RoadmapError(f"cannot load {path}: {e}") from None
            result["generated"] = True
            result["modified_at"] = datetime.fromtimestamp(modified, timezone.utc).isoformat()
        return result

    def documents(self, repo: str, kind: str, name: str) -> dict[str, Any]:
        """The markdown the roadmap records for one change or spec: [{label, path, text}]; text is None for a file that moved."""
        found = self.read(repo)
        if not found["generated"]:
            raise RoadmapError("No roadmap yet. Click Refresh to generate it.")
        nodes = {node.id: node for node in load_graph(found["path"]).nodes()}
        node = nodes.get(f"{kind}:{name}") if kind in ("change", "spec") else None
        if node is None:
            raise RoadmapError(f"no {kind} {name!r} in this roadmap; click Refresh")
        base = Path(found["path"]).parent.resolve()
        if kind == "change":
            wanted = [(dep.removeprefix(f"doc:{name}/"), nodes[dep].meta["path"]) for dep in node.deps]
        elif node.meta.get("path"):
            wanted = [("spec", node.meta["path"])]
            wanted += [(f"pending in {c}", nodes[f"doc:{c}/specs/{name}"].meta["path"]) for c in node.meta["modified_by"]]
        else:  # a draft exists only as the deltas of its changes
            wanted = [(f"delta from {c}", nodes[f"doc:{c}/specs/{name}"].meta["path"]) for c in node.meta["modified_by"]]
        return {"kind": kind, "name": name,
                "documents": [{"label": label, "path": path, "text": _markdown(base, path)} for label, path in wanted]}

    def refresh(self, repo: str) -> dict[str, Any]:
        self._graph_store(repo)
        return self.read(repo)

    def snapshot(self, repo: str, name: str) -> dict[str, Any]:
        """Save a named snapshot; returns the refreshed roadmap plus `snapshot`, the saved file."""
        if not name.strip():
            raise RoadmapError("Enter a snapshot name")
        out = self._graph_store(repo, f"--snapshot={name}")
        saved = next((line.removeprefix("snapshot ") for line in out.splitlines() if line.startswith("snapshot ")), None)
        return {**self.read(repo), "snapshot": saved}
