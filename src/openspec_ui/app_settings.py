"""How the app runs the agent: the choices a user makes on the Settings page, kept in a YAML file.

Precedence for each setting: chosen in the app (the file), then the engine's environment, then the default. Everything is
read again for each turn, so a choice applies from the next turn and a running turn keeps what it started with. Only values from
the lists and ranges below are accepted; nothing here can name a program, an address or a key, or touch permissions.
"""

from __future__ import annotations

import importlib.util
import os
import re
import shutil
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Mapping, Optional

import yaml

from .config import Settings

RUNNERS = {"cli": "claude -p", "sdk": "Claude Agent SDK"}
MODEL_ALIASES = ("opus", "sonnet", "haiku", "fable")
EFFORTS = ("low", "medium", "high", "xhigh", "max")
TURNS_MIN, TURNS_MAX = 1, 10
KEYS = ("runner", "model", "effort", "max_turns")
_MODEL_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:\[\]/-]{0,99}")
SDK_MISSING = "The Agent SDK is not installed. Run `pip install 'openspec-console[sdk]'` where the engine runs."

# Known coding agents: command, name, and whether the Console can run it with permission requests reaching the user.
AGENTS = (("claude", "Claude Code", True), ("codex", "Codex CLI", False), ("gemini", "Gemini CLI", False))


class SettingsError(RuntimeError):
    """The settings cannot be used or changed; the message is safe to show."""


@dataclass(frozen=True)
class Effective:
    """What the next turn uses. `model` and `effort` are only what is chosen: None passes no option."""

    runner: str
    model: Optional[str]
    effort: Optional[str]
    max_turns: int


def sdk_installed() -> bool:
    try:
        return importlib.util.find_spec("claude_agent_sdk") is not None
    except (ImportError, ValueError):
        return False


class AppSettings:
    def __init__(self, settings: Settings, env: Optional[Mapping[str, str]] = None) -> None:
        self._settings = settings
        self._env = os.environ if env is None else env

    @property
    def path(self) -> Path:
        return self._settings.settings_file

    # --- the file

    def _read_file(self) -> dict[str, Any]:
        try:
            text = self.path.read_text(encoding="utf-8")
        except FileNotFoundError:
            return {}
        except (OSError, UnicodeDecodeError) as e:
            raise SettingsError(f"The settings file {self.path} cannot be read: {e}") from None
        try:
            data = yaml.safe_load(text)
        except yaml.YAMLError as e:
            raise SettingsError(f"The settings file {self.path} is not valid YAML: {e}") from None
        if data is None:
            return {}
        if not isinstance(data, dict):
            raise SettingsError(f"The settings file {self.path} must hold a mapping of settings.")
        return data

    def models(self, data: Optional[dict[str, Any]] = None) -> list[str]:
        """The built-in aliases and those the file adds under `models:`."""
        data = self._read_file() if data is None else data
        extra = data.get("models", [])
        if not isinstance(extra, list) or not all(isinstance(m, str) and _MODEL_NAME.fullmatch(m) for m in extra):
            raise SettingsError(f"`models` in {self.path} must be a list of model names.")
        return [*MODEL_ALIASES, *(m for m in dict.fromkeys(extra) if m not in MODEL_ALIASES)]

    def _check(self, key: str, value: Any, models: list[str]) -> None:
        """Raise unless `value` is one the engine offers for `key`."""
        if key == "runner":
            if value not in RUNNERS:
                raise SettingsError(f"runner must be one of {', '.join(RUNNERS)}.")
            if value == "sdk" and not sdk_installed():
                raise SettingsError(SDK_MISSING)
        elif key == "model":
            if value not in models:
                raise SettingsError(f"model {value!r} is not offered; add it under `models:` in {self.path}.")
        elif key == "effort":
            if value not in EFFORTS:
                raise SettingsError(f"effort must be one of {', '.join(EFFORTS)}.")
        elif key == "max_turns":
            if isinstance(value, bool) or not isinstance(value, int) or not TURNS_MIN <= value <= TURNS_MAX:
                raise SettingsError(f"max_turns must be a whole number from {TURNS_MIN} to {TURNS_MAX}.")

    def chosen(self) -> dict[str, Any]:
        """The user's validated choices. A file that does not hold valid settings raises, and is never overwritten."""
        data = self._read_file()
        models = self.models(data)
        out = {}
        for key in KEYS:
            if data.get(key) is not None:
                try:
                    self._check(key, data[key], models)
                except SettingsError as e:
                    raise SettingsError(f"{self.path}: {e}") from None
                out[key] = data[key]
        return out

    # --- what is in force

    def values(self) -> dict[str, dict[str, Any]]:
        """Each setting as {value, source}, source being app | environment | default."""
        chosen = self.chosen()
        s, env = self._settings, self._env

        def pick(key: str, env_name: Optional[str], from_env: Any, default: Any) -> dict[str, Any]:
            if key in chosen:
                return {"value": chosen[key], "source": "app"}
            if (env_name and env.get(env_name)) or (from_env is not None and from_env != default):
                return {"value": from_env, "source": "environment"}
            return {"value": default, "source": "default"}

        return {
            "runner": pick("runner", "OPENSPEC_UI_RUNNER", s.runner, "cli"),
            "model": pick("model", "ANTHROPIC_MODEL", env.get("ANTHROPIC_MODEL"), None),
            "effort": pick("effort", None, None, None),
            "max_turns": pick("max_turns", "OPENSPEC_UI_MAX_TURNS", s.max_turns, 3),
        }

    def current(self) -> Effective:
        """What the next turn uses. Raises SettingsError when the file cannot be used."""
        chosen = self.chosen()
        values = self.values()
        return Effective(runner=values["runner"]["value"], model=chosen.get("model"), effort=chosen.get("effort"),
                         max_turns=values["max_turns"]["value"])

    def update(self, changes: Mapping[str, Any]) -> None:
        """Set the given settings; None removes a choice. All or nothing, and written atomically."""
        self.chosen()  # a file that does not hold valid settings stops here, untouched
        data = self._read_file()
        models = self.models(data)
        for key, value in changes.items():
            if key not in KEYS:
                raise SettingsError(f"{key!r} is not a setting.")
            if value is None:
                data.pop(key, None)
            else:
                self._check(key, value, models)
                data[key] = value
        self.path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=self.path.parent, prefix=".settings-", suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                yaml.safe_dump(data, f, sort_keys=False)
            os.replace(tmp, self.path)
        except BaseException:
            Path(tmp).unlink(missing_ok=True)
            raise

    def choices(self) -> dict[str, Any]:
        try:
            models = self.models()
        except SettingsError:
            models = list(MODEL_ALIASES)
        return {
            "runner": [{"id": "cli", "label": RUNNERS["cli"], "available": True, "note": None},
                       {"id": "sdk", "label": RUNNERS["sdk"], "available": sdk_installed(),
                        "note": None if sdk_installed() else SDK_MISSING}],
            "model": models, "effort": list(EFFORTS), "max_turns": {"min": TURNS_MIN, "max": TURNS_MAX},
        }


def agents(timeout: float = 5.0) -> list[dict[str, Any]]:
    """Which known coding agents are on the engine's PATH, with their versions."""
    found = []
    for command, name, supported in AGENTS:
        path = shutil.which(command)
        version = None
        if path:
            try:
                done = subprocess.run([path, "--version"], capture_output=True, text=True, timeout=timeout)
                version = (done.stdout or done.stderr).strip().splitlines()[0][:80] if (done.stdout or done.stderr).strip() else None
            except (OSError, subprocess.SubprocessError):
                pass
        found.append({"id": command, "name": name, "installed": bool(path), "version": version, "supported": supported})
    return found
