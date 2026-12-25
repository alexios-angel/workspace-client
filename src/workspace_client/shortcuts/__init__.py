"""Jobs that take several calls, or one that is hard to put together, each as one command."""

from __future__ import annotations

from abc import ABC, abstractmethod
from argparse import ArgumentParser, Namespace
from typing import TYPE_CHECKING

from workspace_client import plugins
from workspace_client.errors import WorkspaceError

if TYPE_CHECKING:
    from workspace_client.client import Client

GROUP = "workspace_client.shortcuts"


class Shortcut(ABC):
    """One command: `workspace-client +NAME`. The first line of its docstring says what it does.

    An entry point in the group `workspace_client.shortcuts` gives it its name.
    """

    @abstractmethod
    def options(self, parser: ArgumentParser) -> None:
        """Add what the command takes to the parser. `--sign-in` and `--dry-run` are there."""

    @abstractmethod
    def run(self, client: Client, options: Namespace) -> object:
        """Do the job, and return what to print: text as it is, all else as JSON, None nothing.

        An iterator is printed as it goes, with one line of JSON for each thing that it gives.

        What goes wrong is a WorkspaceError, whose message is printed on one line.
        """


def names() -> list[str]:
    """The shortcuts that are installed."""
    return plugins.names(GROUP)


def load(name: str) -> Shortcut:
    """The shortcut with this name."""
    made = plugins.load(GROUP, name)
    try:
        return made()
    except Exception as error:
        raise WorkspaceError(f"{name} does not work: {type(error).__name__}: {error}") from error
