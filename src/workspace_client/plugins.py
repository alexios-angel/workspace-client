"""Finding what this package and others offer under an entry-point group."""

from __future__ import annotations

from importlib.metadata import entry_points
from typing import Any

from workspace_client.errors import WorkspaceError, WrongCall


def names(group: str) -> list[str]:
    """The names that installed packages offer in a group, in alphabetical order."""
    return sorted({entry.name for entry in entry_points(group=group)})


def load(group: str, name: str) -> Any:
    """Import what a name stands for."""
    entry = next(iter(entry_points(group=group, name=name)), None)
    if entry is None:
        raise WrongCall(f"there is no {name!r} here. There is: {', '.join(names(group))}")
    try:
        return entry.load()
    except Exception as error:
        raise WorkspaceError(
            f"{name}, from {entry.value}, does not load: {type(error).__name__}: {error}"
        ) from error
