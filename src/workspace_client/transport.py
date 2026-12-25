"""Sending calls to Google: signed, repeated where that does no harm, with errors in plain words."""

from __future__ import annotations

import logging
import random
import time
from collections.abc import Iterator
from importlib.metadata import version
from urllib.parse import urlsplit

import requests
from google.auth.exceptions import RefreshError, TransportError
from google.auth.transport.requests import Request

from workspace_client.call import Call
from workspace_client.errors import (
    SCOPES,
    ConnectionLost,
    DryRun,
    NotSignedIn,
    Refused,
    WorkspaceError,
    WrongCall,
)
from workspace_client.sign_in import SIGN_IN, SignIn

# Google asks for waits that double, each with up to a second added by chance.
WAITS = (1, 2, 4, 8, 16, 32)
LONGEST = 300  # seconds. When Google wants more, the user should know instead of waiting
TIMEOUT = (10, 300)  # seconds: to connect, and between two parts of an answer
AGENT = f"workspace-client/{version('workspace-client')} (gzip)"

log = logging.getLogger(__name__)


class Transport:
    """What stands between the calls and the network."""

    def __init__(
        self, sign_in: SignIn, session: requests.Session | None = None, dry_run: bool = False
    ) -> None:
        """Send through a session of requests, which can have proxies and adapters of its own.

        In a dry run nothing is sent: the first call is a DryRun.
        """
        self.sign_in = sign_in
        self._session = session or requests.Session()
        self._signer = Request(self._session)
        self._dry_run = dry_run

    def send(self, call: Call, *, stream: bool = False) -> requests.Response:
        """Send a call and return Google's answer. An answer that is an error is a Refused.

        After a limit is reached, and after the trouble that passes when the call can be repeated,
        it waits and sends the call again. With `stream`, the caller reads what the answer holds.
        """
        if self._dry_run:
            raise DryRun(call)
        waits = iter(WAITS)
        while True:
            try:
                return self._send_once(call, stream)
            except WorkspaceError as error:
                pause = self._pause_after(error, call, waits)
                if pause is None:
                    raise
                if pause:
                    log.info("%s. Trying again in %.0f seconds", error, pause)
            time.sleep(pause)

    def _pause_after(self, error: WorkspaceError, call: Call, waits: Iterator[int]) -> float | None:
        """For how long to wait before the call is sent again. None: that is no use, or not safe."""
        if error.is_scope:
            return 0 if self.sign_in.advance() else None
        if not (error.is_limit or (error.is_passing and call.is_repeatable)):
            return None
        wait = next(waits, None)
        if wait is None or error.wait > LONGEST:
            return None
        return max(wait + random.random(), error.wait)

    def _send_once(self, call: Call, stream: bool) -> requests.Response:
        answer = self._ask(call, stream)
        if answer.status_code == 401 and call.scopes:
            self._renew(call)
            answer = self._ask(call, stream)
        if answer.status_code >= 400:
            raise _refusal(call, answer)
        return answer

    def _ask(self, call: Call, stream: bool) -> requests.Response:
        headers = {"User-Agent": AGENT, **call.headers}
        try:
            if call.scopes:
                self._sign(call, headers)
            return self._session.request(
                call.method,
                call.url,
                json=call.body,
                data=call.content,
                headers=headers,
                stream=stream,
                timeout=TIMEOUT,
            )
        except requests.exceptions.InvalidHeader:  # its text would show the token
            raise NotSignedIn(f"{call.name}: what the sign-in gave is no access token") from None
        except requests.exceptions.InvalidJSONError as error:
            raise WrongCall(f"{call.name}: the body is no JSON: {error}") from error
        except (requests.RequestException, TransportError) as error:
            doubt = "" if call.is_repeatable else ". What you asked for may have happened or not."
            raise ConnectionLost(f"{call.name}: Google did not answer: {error}{doubt}") from error

    def _sign(self, call: Call, headers: dict[str, str]) -> None:
        """Add the sign-in to the headers. It goes to Google and to nobody else."""
        where = urlsplit(call.url)
        if where.scheme != "https" or not f".{where.hostname}".endswith(".googleapis.com"):
            raise WorkspaceError(f"{call.name}: your sign-in is not sent to {call.url}")
        credentials = self.sign_in.credentials(call.scopes)
        try:
            credentials.before_request(self._signer, call.method, call.url, headers)
        except RefreshError as error:
            raise self._ended(error) from error

    def _renew(self, call: Call) -> None:
        """Get a new token: Google no longer takes the one we have."""
        try:
            self.sign_in.credentials(call.scopes).refresh(self._signer)
        except RefreshError as error:
            raise self._ended(error) from error

    def _ended(self, error: RefreshError) -> NotSignedIn:
        way = f" with {self.sign_in.name}" if self.sign_in.name else ""
        said = str(error.args[0]) if error.args else "no reason given"
        return NotSignedIn(f"the sign-in{way} no longer works: {said}. To see how: {SIGN_IN}")


def _refusal(call: Call, answer: requests.Response) -> Refused:
    """Google's error, in its own words."""
    error = _error_in(answer)
    status, said = answer.status_code, error.get("message") or answer.reason or "no reason given"
    given = [one.get("reason") for one in (*error.get("details", ()), *error.get("errors", ()))]
    reasons = [reason for reason in (*given, error.get("status")) if reason]
    if not SCOPES.isdisjoint(reasons):
        said += f" The sign-in needs one of these scopes: {', '.join(call.scopes)}"
    wait = _seconds(answer.headers.get("Retry-After"))
    if wait > LONGEST:
        said += f" It wants to be asked again in {wait / 60:.0f} minutes"
    return Refused(f"{call.name}: Google answered {status}: {said}", status, reasons, wait)


def _error_in(answer: requests.Response) -> dict:
    """What the answer says about the error. Some servers of Google's answer with a web page."""
    try:
        said = answer.json()
    except ValueError:
        return {}
    error = said.get("error") if isinstance(said, dict) else None
    if isinstance(error, str):
        return {"message": said.get("error_description", error), "status": error}
    return error if isinstance(error, dict) else {}


def _seconds(retry_after: str | None) -> float:
    """The header Retry-After, when it is a number of seconds. It can also be a date."""
    return float(retry_after) if retry_after and retry_after.isdecimal() else 0.0
