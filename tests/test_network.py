"""What Google publishes today still has the shape that this package reads. Needs no account."""

import pytest

from workspace_client import Client, DryRun

pytestmark = pytest.mark.network

CALLS = {
    "drive": lambda api: api.files.list(pageSize=1),
    "gmail": lambda api: api.users.messages.list(userId="me"),
    "sheets": lambda api: api.spreadsheets.values.get(spreadsheetId="x", range="A1"),
    "docs": lambda api: api.documents.get(documentId="x"),
    "slides": lambda api: api.presentations.create({"title": "x"}),
    "calendar": lambda api: api.events.list(calendarId="primary"),
    "tasks": lambda api: api.tasklists.list(),
    "people": lambda api: api.people.get(resourceName="people/me", personFields="names"),
    "admin:directory_v1": lambda api: api.users.list(customer="my_customer"),
}


@pytest.mark.parametrize("name", CALLS)
def test_a_call_can_be_made(name):
    with pytest.raises(DryRun) as stopped:
        CALLS[name](Client(dry_run=True).api(name))
    assert ".googleapis.com/" in stopped.value.call.url
    assert stopped.value.call.scopes
