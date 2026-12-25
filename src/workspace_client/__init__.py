"""Call any Google Workspace API from Python or the shell."""

from workspace_client.call import Call
from workspace_client.client import Client
from workspace_client.errors import (
    ConnectionLost,
    DryRun,
    NotSignedIn,
    Refused,
    WorkspaceError,
    WrongCall,
)
from workspace_client.shortcuts import Shortcut

__all__ = [
    "Call",
    "Client",
    "ConnectionLost",
    "DryRun",
    "NotSignedIn",
    "Refused",
    "Shortcut",
    "WorkspaceError",
    "WrongCall",
]
