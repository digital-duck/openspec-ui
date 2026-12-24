"""Spots tool calls that look like they destroy something, so that Accept All does not answer them.

This reads the text of a call. It is a precaution, not a guard: a script or a program the agent runs can delete
things without any of these words appearing. It errs towards asking."""

from __future__ import annotations

import re
import shlex
from typing import Any, Optional

# a command word on its own: `rm -r x`, `/bin/rm`, `xargs rm`, `git rm`; not `--rm`, `form` or `rm.txt`
_COMMAND = r"(?<![\w.-])(?:rm|rmdir|unlink|shred|truncate|mkfs(?:\.\w+)?|wipefs|dropdb|sudo)(?![\w.-])"
_GIT = r"\bgit\b[^|;&\n]*?\s"  # `git`, its own options, then what follows
_PATTERNS = (
    _COMMAND,
    r"\bdd\b[^|;&\n]*\bof=",
    r"\s-delete\b",  # find
    _GIT + r"reset\b[^|;&\n]*--hard",
    _GIT + r"(?:clean|restore)\b",
    _GIT + r"checkout\b[^|;&\n]*\s(?:--(?=\s|$)|\.(?=\s|$)|-f\b|--force)",
    _GIT + r"push\b[^|;&\n]*(?:\s-f\b|--force|--delete|--mirror|\s:\S|\s\+\S)",
    _GIT + r"(?:branch|tag)\b[^|;&\n]*\s(?:-D|-d|--delete)\b",
    _GIT + r"stash\s+(?:drop|clear)\b",
    r"(?i:\bdelete\s+from\b)",
    r"(?i:\bdrop\s+(?:table|database|schema|view|index|column|collection)\b)",
    r"(?i:\btruncate\s+table\b)",
    r"\b(?:rmtree|rmSync|rmdirSync|unlinkSync|removedirs|drop_all|dropDatabase|deleteMany)\b",
    r"\bos\.(?:remove|unlink|rmdir)\b|\.unlink\(",
    r"\b(?:docker|podman)\b[^|;&\n]*\bprune\b",
    r"\b(?:kubectl|helm|gh|aws|gcloud|az)\b[^|;&\n]*\s(?:delete|uninstall|rm)\b",
    r"\bterraform\b[^|;&\n]*\bdestroy\b",
)
_DESTRUCTIVE = re.compile("|".join(f"(?:{p})" for p in _PATTERNS))
_TOOL_NAME = re.compile(r"delete|remove|destroy|drop|trash|truncate", re.IGNORECASE)


# Cleaning up a scratch folder is routine: `rm -rf "$d"` after `d=$(mktemp -d)`, or `rm -rf /tmp/x`. Only an `rm` or `rmdir`
# whose every target is plainly inside a temp folder is let through; anything else in the command is still judged.
_RM = re.compile(r"(?<![\w.-])(rm|rmdir)(?![\w.-])([^;&|\n]*)")
_MKTEMP = re.compile(r"(?<![\w$])(\w+)=[\"']?(?:\$\(|`)\s*mktemp\b")
_TEMP_ROOTS = ("/tmp/", "/var/tmp/", "$TMPDIR/", "${TMPDIR}/")
_REDIRECT = re.compile(r"^\d*[<>]|^&>")


def _temp_variables(command: str) -> set[str]:
    """Variables set once, from `mktemp`, and to nothing else."""
    return {v for v in _MKTEMP.findall(command) if len(re.findall(rf"(?<![\w$]){v}=", command)) == 1}


def _in_temp(target: str, variables: set[str]) -> bool:
    if not target or ".." in target.split("/") or re.search(r"[*?\[`]|\$\(", target):
        return False
    for v in variables:
        if re.fullmatch(rf"\$(?:{v}|\{{{v}\}})(?:/[^$]+)?", target):
            return True
    return any(target.startswith(r) and len(target) > len(r) and "$" not in target[len(r):] for r in _TEMP_ROOTS)


def _scratch_cleanup(match: re.Match[str], command: str, variables: set[str]) -> bool:
    if re.search(r"\bgit\s+$", command[:match.start()]):
        return False
    try:
        words = [w for w in shlex.split(match.group(2)) if not _REDIRECT.match(w)]
    except ValueError:
        return False
    flags = [w for w in words if w.startswith("-")]
    targets = [w for w in words if not w.startswith("-")]
    if any(not re.fullmatch(r"-[rRfvdI]+|--(?:recursive|force|verbose|dir)", f) for f in flags):
        return False
    return bool(targets) and all(_in_temp(t, variables) for t in targets)


def _without_scratch_cleanup(command: str) -> str:
    variables = _temp_variables(command)
    return _RM.sub(lambda m: " " if _scratch_cleanup(m, command, variables) else m.group(0), command)


def looks_destructive(tool: str, inp: dict[str, Any]) -> Optional[str]:
    """What in this call looks destructive, or None. File writes and edits are ordinary work and are not flagged."""
    if tool == "Bash":
        found = _DESTRUCTIVE.search(_without_scratch_cleanup(str(inp.get("command") or "")))
        return " ".join(found.group(0).split())[:60] if found else None
    return tool if _TOOL_NAME.search(tool) else None
