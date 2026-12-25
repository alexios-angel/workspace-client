"""The way in: `Client().drive.files.list(pageSize=5)`."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

import requests
from google.auth.credentials import Credentials

from workspace_client.description import Place
from workspace_client.discovery import Discovery
from workspace_client.errors import WorkspaceError
from workspace_client.resources import Resource
from workspace_client.sign_in import SignIn
from workspace_client.transport import Transport


class Client:
    """Google's APIs, each by its name: `client.drive`, `client.gmail`, `client.calendar`."""

    def __init__(
        self,
        credentials: Credentials | None = None,
        *,
        sign_in: str | None = None,
        scopes: Sequence[str] = (),
        session: requests.Session | None = None,
        dry_run: bool = False,
    ) -> None:
        """Sign in with credentials from google-auth, or in the way named, or try each way.

        `scopes` is what a service account asks for. Without it, that is the first scope which
        Google lists for a method. `session` can have proxies and adapters of its own. In a dry
        run nothing is sent: the first call raises a DryRun that holds it.
        """
        session = session or requests.Session()
        self._sign_in = SignIn(sign_in, credentials, scopes)
        self._transport = Transport(self._sign_in, session, dry_run)
        self._discovery = Discovery(Transport(self._sign_in, session))
        self._found: dict[str, Resource] = {}

    def __getattr__(self, name: str) -> Any:
        """The API with this name."""
        if name.startswith("_"):  # notebooks and copy() look for names like these
            raise AttributeError(name)
        try:
            return self.api(name)
        except WorkspaceError as error:
            raise AttributeError(str(error)) from error

    def api(self, name: str) -> Any:
        """The API with this name, or one version of it: "admin:directory_v1"."""
        if name not in self._found:
            description = self._discovery.describe(name)
            self._found[name] = Resource(self._transport, Place(description, name, description))
        return self._found[name]

    def apis(self) -> list[dict[str, Any]]:
        """Google's list of its APIs. Each has a `name`, a `version`, a `title` and `preferred`."""
        return self._discovery.apis()
