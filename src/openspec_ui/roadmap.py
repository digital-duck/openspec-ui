"""Roadmaps of OpenSpec repos, through the store command (`openspec-store`, or `graph-store` while it is installed) and its `roadmap` subcommand.

The command owns repo resolution, generation, snapshots and every rule about them; zinet loads the file it writes. Nothing
about a roadmap is stored in the database: `milestones.yaml`, `roadmap.graph.yaml` and snapshots are files in the repo's
OpenSpec root.
"""

from __future__ import annotations

import json
import subprocess
import threading
import time
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Sequence

from zinet import load_graph
from zinet.openspec.roadmap import load_roadmap

REQUIRES = "the Console needs a current `{name}` with `roadmap` and `locations` (set OPENSPEC_UI_STORE_COMMAND to its name or path)"
CACHE_SECONDS = 3.0  # one page view asks for the registered repos several times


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
    def __init__(self, binary: str = "openspec-store", timeout: float = 60.0,
                 store_dir: Path | str | Sequence[Path | str] | None = None, default: bool = False) -> None:
        """`store_dir`: one checkout or several; each is read and the answers are merged by repo id."""
        self.binary, self.timeout, self.default = binary, timeout, default  # `default`: no command was configured
        many = [store_dir] if isinstance(store_dir, (str, Path)) else list(store_dir or [])
        found: dict[Path, Path] = {}
        for each in many:
            if str(each).strip():
                path = Path(each).expanduser()
                found.setdefault(path.resolve(), path)
        self.store_dirs: list[Path] = list(found.values())
        self._stores: tuple[float, list[dict[str, Any]]] | None = None
        self._writing: dict[str, threading.Lock] = defaultdict(threading.Lock)  # per repo: two turns can end together

    @property
    def name(self) -> str:
        """The command as a person types it: the file name, not the path it was configured with."""
        return Path(self.binary).name or self.binary

    def info(self, version: bool = False) -> dict[str, Any]:
        """Which command and checkout are in force. The version costs a subprocess, so it is asked for only on request."""
        found: dict[str, Any] = {"command": self.binary, "name": self.name, "store_dirs": [str(d) for d in self.store_dirs],
                                 "version": None}
        if version:
            try:
                done = subprocess.run([self.binary, "--version"], capture_output=True, text=True, timeout=5)
                text = (done.stdout or done.stderr).strip()
                found["version"] = text.splitlines()[0][:80] if text and done.returncode == 0 else None
            except (OSError, subprocess.SubprocessError):
                pass
        return found

    def _exec(self, argv: list[str]) -> str:
        try:
            done = subprocess.run(argv, capture_output=True, text=True, timeout=self.timeout)
        except FileNotFoundError:
            if self.default:
                raise RoadmapError(f"`{self.name}` not found: it is a dependency of the Console. Reinstall with "
                                   f"`pip install -e .` in the openspec-ui folder, or name another command in OPENSPEC_UI_STORE_COMMAND") from None
            raise RoadmapError(f"`{argv[0]}` not found: {REQUIRES.format(name=self.name)}") from None
        except subprocess.TimeoutExpired:
            raise RoadmapError(f"`{argv[0]}` did not finish within {self.timeout:g} seconds") from None
        except OSError as e:
            raise RoadmapError(f"cannot run `{argv[0]}`: {e}") from None
        if done.returncode != 0:
            message = (done.stderr.strip() or done.stdout.strip() or f"exit code {done.returncode}").removeprefix("Error: ")
            if "No such command" in message or "No such option" in message:
                message = f"`{argv[0]}` is too old: {REQUIRES.format(name=self.name)}"
            raise RoadmapError(message)
        return done.stdout

    def _locations(self, folder: Path | None) -> list[dict[str, Any]]:
        """One call of `locations --json`, for one checkout or (None) the command's own."""
        argv = [self.binary, "locations", "--json"] + (["--store", str(folder)] if folder else [])
        try:
            return [{"id": s["id"], "store": s["store"], "path": s["path"], "missing": s["missing"], "url": s["url"]}
                    for s in json.loads(self._exec(argv))["stores"]]
        except (ValueError, KeyError, TypeError) as e:
            raise RoadmapError(f"unexpected `{self.name} locations` output: {e}") from None

    @staticmethod
    def _merged(answers: list[tuple[Path | None, list[dict[str, Any]]]]) -> list[dict[str, Any]]:
        """One entry per repo id, from the answers given per checkout, in order. Its code folder is the record of the
        checkout that holds its store folder, else the first checkout that records one."""
        order: list[str] = []
        records: dict[str, list[tuple[Path | None, dict[str, Any]]]] = {}
        for folder, answer in answers:
            for entry in answer:
                if entry["id"] not in records:
                    order.append(entry["id"])
                records.setdefault(entry["id"], []).append((folder, entry))
        merged = []
        for repo in order:
            first = records[repo][0][1]
            holder = Path(first["store"]).parent
            held = [e for f, e in records[repo] if e["path"] and f is not None and f.resolve() == holder.resolve()]
            chosen = held[0] if held else next((e for _, e in records[repo] if e["path"]), first)
            merged.append({**first, "path": chosen["path"], "missing": chosen["missing"], "url": chosen["url"] or first["url"],
                           "checkout": str(holder), "checkout_name": holder.name})
        return merged

    def stores(self, fresh: bool = False) -> list[dict[str, Any]]:
        """The registered stores with where their code is: [{id, store, path, missing, url}]."""
        if not fresh and self._stores and time.monotonic() - self._stores[0] < CACHE_SECONDS:
            return self._stores[1]
        for folder in self.store_dirs:
            if not folder.is_dir():
                raise RoadmapError(f"OPENSPEC_UI_STORE_DIR has {str(folder)!r}, which is not a folder")
        found = self._merged([(folder, self._locations(folder)) for folder in self.store_dirs] if self.store_dirs else [(None, self._locations(None))])
        self._stores = (time.monotonic(), found)
        return found

    def store(self, repo: str) -> dict[str, Any]:
        """The registered store of that name. Anything else, a path included, is refused."""
        for store in self.stores():
            if store["id"] == repo:
                return store
        raise RoadmapError(f"{repo!r} is not a registered repo; register it with `{self.name} register <folder>`")

    def _graph_store(self, repo: str, *args: str) -> str:
        self.store(repo)
        if repo.startswith("-"):
            raise RoadmapError(f"not a repo: {repo!r}")
        # `--repo=value` keeps a value from ever being read as another option
        return self._exec([self.binary, "roadmap", f"--repo={repo}", *args])

    def repos(self, fresh: bool = False) -> list[dict[str, Any]]:
        """The registered stores for the picker. The default is the one whose code is the folder the engine was started in, else the first with code."""
        stores = self.stores(fresh)
        target = str(Path.cwd().resolve())
        default = next((s["id"] for s in stores if s["path"] == target),
                       next((s["id"] for s in stores if s["path"] and not s["missing"]), None))
        return [{"value": s["id"], "label": s["id"], "path": s["path"], "missing": s["missing"], "default": s["id"] == default,
                 "checkout": s["checkout"], "checkout_name": s["checkout_name"]}
                for s in stores]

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
        with self._writing[repo]:
            self._graph_store(repo)
            return self.read(repo)

    def snapshot(self, repo: str, name: str) -> dict[str, Any]:
        """Save a named snapshot; returns the refreshed roadmap plus `snapshot`, the saved file."""
        if not name.strip():
            raise RoadmapError("Enter a snapshot name")
        with self._writing[repo]:
            out = self._graph_store(repo, f"--snapshot={name}")
        saved = next((line.removeprefix("snapshot ") for line in out.splitlines() if line.startswith("snapshot ")), None)
        return {**self.read(repo), "snapshot": saved}
