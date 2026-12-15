"""Run the target repo's local test command and capture it as evidence."""

from __future__ import annotations

import shlex
import subprocess
from dataclasses import dataclass
from pathlib import Path

MAX_OUTPUT_CHARS = 200_000


@dataclass(frozen=True)
class TestRunResult:
    __test__ = False  # not a pytest class

    command: str
    exit_code: int
    output: str
    truncated: bool = False

    @property
    def passed(self) -> bool:
        return self.exit_code == 0


def run_tests(command: str, cwd: Path, timeout: float = 1800) -> TestRunResult:
    """Run `command` in cwd (no shell). Never raises for test failures or timeouts."""
    try:
        argv = shlex.split(command)
        if not argv:
            raise ValueError("empty test command")
        proc = subprocess.run(argv, cwd=cwd, capture_output=True, text=True, timeout=timeout)
        out, code = proc.stdout + proc.stderr, proc.returncode
    except subprocess.TimeoutExpired as e:
        partial = (e.stdout or b"") if isinstance(e.stdout, bytes) else (e.stdout or "")
        out = (partial.decode(errors="replace") if isinstance(partial, bytes) else partial) + f"\n[timed out after {timeout}s]"
        code = 124
    except (FileNotFoundError, ValueError) as e:
        out, code = f"could not run test command: {e}", 127
    truncated = len(out) > MAX_OUTPUT_CHARS
    if truncated:
        out = out[:MAX_OUTPUT_CHARS // 2] + "\n[... output truncated ...]\n" + out[-MAX_OUTPUT_CHARS // 2:]
    return TestRunResult(command=command, exit_code=code, output=out, truncated=truncated)
