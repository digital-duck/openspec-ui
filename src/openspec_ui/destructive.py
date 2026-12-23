"""Spots tool calls that look like they destroy something, so that Accept All does not answer them.

This reads the text of a call. It is a precaution, not a guard: a script or a program the agent runs can delete
things without any of these words appearing. It errs towards asking."""

from __future__ import annotations

import re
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


def looks_destructive(tool: str, inp: dict[str, Any]) -> Optional[str]:
    """What in this call looks destructive, or None. File writes and edits are ordinary work and are not flagged."""
    if tool == "Bash":
        found = _DESTRUCTIVE.search(str(inp.get("command") or ""))
        return " ".join(found.group(0).split())[:60] if found else None
    return tool if _TOOL_NAME.search(tool) else None
