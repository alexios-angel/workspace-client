"""What calls are signed with.

A way to sign in is a function that takes nothing. It returns credentials from google-auth, or None
when it is not set up on this computer. Its docstring says how to set it up. The entry points in
the group `workspace_client.sign_ins` name the functions, those of this package included.
"""

from __future__ import annotations

import inspect
import json
import logging
import os
import shutil
import socket
import subprocess
import warnings
from collections.abc import Callable, Iterator, Sequence
from datetime import datetime
from pathlib import Path

import google.auth
import google.auth.credentials
import google.oauth2.credentials
from google.auth.credentials import Credentials
from google.auth.exceptions import DefaultCredentialsError, RefreshError

from workspace_client import plugins
from workspace_client.errors import NotSignedIn, WorkspaceError

GROUP = "workspace_client.sign_ins"
FIRST, LAST = ["token"], ["gcloud", "application-default"]
TOKEN = "WORKSPACE_CLIENT_TOKEN"
KEY_FILE = "GOOGLE_APPLICATION_CREDENTIALS"
SIGN_IN = "workspace-client sign-in"
# gcloud has this command for other programs. It gives a token that is good for ten minutes or more.
GCLOUD = ["config", "config-helper", "--format=json", "--min-expiry=10m"]

Way = Callable[[], Credentials | None]

log = logging.getLogger(__name__)


def names() -> list[str]:
    """The ways to sign in, in the order in which they are tried: added ones before gcloud's."""
    ours = FIRST + LAST
    return [*FIRST, *(name for name in plugins.names(GROUP) if name not in ours), *LAST]


def load(name: str) -> Way:
    """The function behind a name."""
    return plugins.load(GROUP, name)


def ask(name: str) -> Credentials | None:
    """The credentials of the way with this name. Added ways can go wrong in any manner."""
    way = load(name)
    try:
        return way()
    except WorkspaceError:
        raise
    except Exception as error:
        raise NotSignedIn(f"{name} does not work: {type(error).__name__}: {error}") from error


def advice(way: Way) -> str:
    """What a way's docstring says, on one line."""
    return " ".join((inspect.getdoc(way) or "nothing is written about it").split())


class SignIn:
    """The credentials that calls are signed with: from the first way that is set up here."""

    def __init__(
        self,
        way: str | None = None,
        credentials: Credentials | None = None,
        scopes: Sequence[str] = (),
    ) -> None:
        """Use the credentials given, or only the way that is named, or try all ways in order.

        The scopes are what a service account asks for. Without them it is the first scope that
        Google lists for the method.
        """
        self.name = "" if credentials else way or ""
        self._chosen = way
        self._left: Iterator[str] | None = iter(()) if credentials else None
        self._credentials = credentials
        self._scopes = tuple(scopes)
        self._scoped: dict[tuple[str, ...], Credentials] = {}

    def credentials(self, scopes: Sequence[str]) -> Credentials:
        """The credentials for a method that takes any one of these scopes."""
        if self._credentials is None and not self.advance():
            raise NotSignedIn(self._nobody())
        wanted = self._scopes or tuple(scopes[:1])
        if wanted not in self._scoped:
            self._scoped[wanted] = google.auth.credentials.with_scopes_if_required(
                self._credentials, wanted
            )
        return self._scoped[wanted]

    def advance(self) -> bool:
        """Go on to the next way that is set up here, and say whether there is one."""
        if self._left is None:
            self._left = iter([self._chosen] if self._chosen else names())
        for name in self._left:
            try:
                found = ask(name)
            except WorkspaceError as error:
                if self._chosen or name in FIRST:  # it was given for this, so nothing replaces it
                    raise
                log.warning("%s", error)
                continue
            if found is not None:
                if self.name:
                    log.info("%s does not cover this. Using %s", self.name, name)
                if name in FIRST:  # whoever gives a token means this one, and no other account
                    self._left = iter(())
                self.name, self._credentials, self._scoped = name, found, {}
                return True
        return False

    def _nobody(self) -> str:
        if self._chosen:
            return f"the sign-in {self._chosen} is not set up here. {advice(load(self._chosen))}"
        return f"you are not signed in to Google on this computer. To see how: {SIGN_IN}"


def from_token() -> Credentials | None:
    """Put an access token that you got elsewhere in the variable WORKSPACE_CLIENT_TOKEN."""
    token = os.environ.get(TOKEN, "").strip()
    if not (token.isascii() and token.isprintable()) or " " in token:
        raise NotSignedIn(f"what {TOKEN} holds is no access token")
    return google.oauth2.credentials.Credentials(token) if token else None


def from_gcloud() -> Credentials | None:
    """For Google Drive, run: gcloud auth login --enable-gdrive-access"""
    program = shutil.which("gcloud")
    if program is None:
        return None
    credentials = _Gcloud(program)
    try:
        credentials.refresh(None)
    except RefreshError as error:
        if "active account" in str(error):
            return None
        raise NotSignedIn(str(error)) from error
    return credentials


def from_application_default() -> Credentials | None:
    """For every service, set up Google's application default credentials.

    With a key file of a service account, put its path in GOOGLE_APPLICATION_CREDENTIALS. For your
    own account, make an OAuth client of the type "Desktop app" in a Google Cloud project, and run:
    gcloud auth application-default login --client-id-file=CLIENT.json --scopes=SCOPE,CLOUD, where
    CLOUD is https://www.googleapis.com/auth/cloud-platform
    """
    if not (os.environ.get(KEY_FILE) or _default_file().is_file() or _is_on_google()):
        return None
    with warnings.catch_warnings():
        # It warns when no project is named for the bill. When that matters, Google's answer says so
        warnings.simplefilter("ignore", UserWarning)
        try:
            return google.auth.default()[0]
        except DefaultCredentialsError as error:
            raise NotSignedIn(f"application-default: {str(error).splitlines()[0]}") from error


def _default_file() -> Path:
    """Where gcloud keeps the application default credentials, as Google documents it."""
    if given := os.environ.get("CLOUDSDK_CONFIG"):
        folder = Path(given)
    elif os.name == "nt":
        folder = Path(os.environ.get("APPDATA", ""), "gcloud")
    else:
        folder = Path.home() / ".config" / "gcloud"
    return folder / "application_default_credentials.json"


def _is_on_google() -> bool:
    """Whether this is one of Google's machines, which know who they are.

    google-auth finds that out as well, but takes 13 seconds to say no.
    """
    if os.environ.get("GCE_METADATA_HOST"):
        return True
    try:
        socket.create_connection(("169.254.169.254", 80), timeout=0.5).close()
    except OSError:
        return False
    return True


class _Gcloud(Credentials):
    """The account that gcloud is signed in with, through the command it has for other programs."""

    def __init__(self, program: str) -> None:
        super().__init__()
        self._command = [program, *GCLOUD]

    def refresh(self, request: object) -> None:  # noqa: ARG002  gcloud sends its own
        """Ask gcloud for a token."""
        try:
            done = subprocess.run(
                self._command,
                stdin=subprocess.DEVNULL,
                capture_output=True,
                encoding="utf-8",
                errors="replace",
                timeout=60,
                check=False,
            )
        except (OSError, subprocess.TimeoutExpired) as error:
            raise RefreshError(f"gcloud gave no token: {error}") from error
        if done.returncode:
            said = done.stderr.strip().splitlines() or [f"exit code {done.returncode}"]
            raise RefreshError(f"gcloud gave no token: {said[0]}")
        try:
            found = json.loads(done.stdout)["credential"]
            token, ends = found["access_token"], found.get("token_expiry")
            expiry = datetime.strptime(ends, "%Y-%m-%dT%H:%M:%SZ") if ends else None
        except (ValueError, LookupError, TypeError) as error:
            raise RefreshError("gcloud gave no token, but something else") from error
        self.token, self.expiry = token, expiry
