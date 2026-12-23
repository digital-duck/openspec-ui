"""The engine client's error, in a module of its own so that it is never defined twice.

Streamlit reloads the modules that changed while it runs. If this class were reloaded with the client, a page's
`except ApiError` could stop matching what an older client raises, and the message would show as a crash."""

from __future__ import annotations

from typing import Optional


class ApiError(Exception):
    """A request failed. `message` is safe to show to the user as-is."""

    def __init__(self, message: str, status: Optional[int] = None) -> None:
        super().__init__(message)
        self.message = message
        self.status = status
