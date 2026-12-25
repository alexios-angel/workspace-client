"""One request to Google, before it is sent."""

from __future__ import annotations

import base64
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any


@dataclass(frozen=True)
class Call:
    """One request to Google.

    `body` is sent as JSON and `content` as it is; a call has one of them or neither. Google takes
    a sign-in that covers any one of the `scopes`. A call without scopes is sent without a sign-in.
    """

    name: str
    method: str
    url: str
    body: Any = None
    content: bytes | None = None
    headers: Mapping[str, str] = field(default_factory=dict)
    scopes: tuple[str, ...] = ()
    is_repeatable: bool = False

    def as_dict(self) -> dict[str, Any]:
        """Describe the call for people: what `--dry-run` prints."""
        shown: dict[str, Any] = {"method": self.method, "url": self.url}
        if self.headers:
            shown["headers"] = dict(self.headers)
        if self.body is not None:
            shown["body"] = self.body
        if self.content is not None:
            shown["content"] = _shown(self.content)
        return shown


def _shown(content: bytes) -> str:
    """The content as text, or in base64 when it is none."""
    try:
        return content.decode("utf-8")
    except UnicodeDecodeError:
        return "base64:" + base64.b64encode(content).decode("ascii")
