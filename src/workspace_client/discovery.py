"""What Google publishes about its APIs, each description kept on disk for a day.

These are Google's "discovery documents": the methods of an API with their parameters, and what
they take and return. Everybody can read them without a sign-in.
"""

from __future__ import annotations

import difflib
import json
import logging
import os
import tempfile
import time
from pathlib import Path
from typing import Any

import platformdirs

from workspace_client.call import Call
from workspace_client.errors import WorkspaceError, WrongCall
from workspace_client.transport import Transport

DIRECTORY = "https://discovery.googleapis.com/discovery/v1/apis"
DAY = 24 * 60 * 60

log = logging.getLogger(__name__)


class Discovery:
    """Google's directory of its APIs, and the description of each."""

    def __init__(self, transport: Transport, folder: Path | None = None) -> None:
        """Keep copies in the folder, or where programs keep such files on this system."""
        self._transport = transport
        self._folder = folder or platformdirs.user_cache_path("workspace-client", appauthor=False)

    def apis(self) -> list[dict[str, Any]]:
        """The entries of Google's directory, with `name`, `version`, `title` and `preferred`."""
        return self._get("directory", DIRECTORY, "items")["items"]

    def describe(self, api: str) -> dict[str, Any]:
        """The description of an API: "drive", or "admin:directory_v1" for one of its versions."""
        name, _, version = api.partition(":")
        apis = self.apis()
        entries = [entry for entry in apis if entry["name"] == name]
        if not entries:
            close = difflib.get_close_matches(name, {entry["name"] for entry in apis}, n=3)
            hint = f". Did you mean {' or '.join(close)}?" if close else ""
            raise WrongCall(f"Google lists no API called {name}{hint}")
        for entry in entries:
            if entry["version"] == version or (not version and entry["preferred"]):
                return self._get(f"{name}_{entry['version']}", entry["discoveryRestUrl"], "rootUrl")
        versions = ", ".join(entry["version"] for entry in entries)
        raise WrongCall(f"{name} has no version {version}. It has: {versions}")

    def _get(self, name: str, address: str, needs: str) -> dict[str, Any]:
        """The copy on disk while it is new, or else what Google says now.

        What does not have the field that it `needs` is something else, or damaged.
        """
        file = self._folder / f"{name}.json"
        if needs in (kept := _read(file, DAY)):
            return kept
        try:
            call = Call(name, "GET", address, is_repeatable=True)
            found = self._transport.send(call).json()
            if needs not in found:
                raise ValueError(f"the answer has no {needs}")
        except (WorkspaceError, ValueError) as error:
            if needs not in (old := _read(file)):
                raise WorkspaceError(f"no description of {name} from Google: {error}") from error
            log.warning("using an old description of %s, because of this: %s", name, error)
            return old
        _write(file, found)
        return found


def _read(file: Path, most: float = float("inf")) -> dict[str, Any]:
    """What a file holds, when it is readable and at most so many seconds old. Else nothing."""
    try:
        if time.time() - file.stat().st_mtime > most:
            return {}
        found = json.loads(file.read_text("utf-8"))
    except (OSError, ValueError):
        return {}
    return found if isinstance(found, dict) else {}


def _write(file: Path, found: dict[str, Any]) -> None:
    """Keep a copy, in one step. Where nothing can be written, it goes on without one."""
    try:
        file.parent.mkdir(parents=True, exist_ok=True)
        number, name = tempfile.mkstemp(dir=file.parent, prefix=f"{file.stem}-")
        with os.fdopen(number, "w", encoding="utf-8") as new:
            json.dump(found, new)
        Path(name).replace(file)
    except OSError as error:
        log.debug("no copy of %s was kept: %s", file.name, error)
