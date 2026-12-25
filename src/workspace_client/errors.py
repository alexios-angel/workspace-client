"""What can go wrong, each as an exception of its own."""

from __future__ import annotations

from collections.abc import Sequence
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from workspace_client.call import Call

LIMITS = {"rateLimitExceeded", "userRateLimitExceeded", "RATE_LIMIT_EXCEEDED"}
SCOPES = {"ACCESS_TOKEN_SCOPE_INSUFFICIENT", "insufficientPermissions"}


class WorkspaceError(Exception):
    """Something went wrong. The message says what, and what to do about it."""

    is_limit = False  # too much was asked in a short time, and Google did nothing with the call
    is_passing = False  # the same call may well work in a moment
    is_scope = False  # the sign-in does not cover this method
    wait = 0.0  # for how many seconds Google wants to be left alone


class WrongCall(WorkspaceError):
    """The call does not fit what Google publishes about its API. Nothing was sent."""


class NotSignedIn(WorkspaceError):
    """There is nothing to sign a call with, or Google does not take it."""


class ConnectionLost(WorkspaceError):
    """No answer came. What was asked for may have happened or not."""

    is_passing = True


class DryRun(WorkspaceError):
    """A dry run came to its first call, which is in `call`. Nothing was sent."""

    def __init__(self, call: Call) -> None:
        """Keep the call that would have been sent."""
        super().__init__(f"{call.name} would have been called")
        self.call = call


class Refused(WorkspaceError):
    """Google answered with an error. `reasons` holds Google's own short words for it."""

    def __init__(
        self, message: str, status: int, reasons: Sequence[str] = (), wait: float = 0
    ) -> None:
        """Keep what Google said, and what follows from it."""
        super().__init__(message)
        self.status = status
        self.reasons = tuple(reasons)
        self.wait = wait
        self.is_limit = status == 429 or (status == 403 and not LIMITS.isdisjoint(reasons))
        self.is_passing = status >= 500
        self.is_scope = status == 403 and not SCOPES.isdisjoint(reasons)
