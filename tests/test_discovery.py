"""Google's descriptions, and the copies of them."""

import os
import time

import pytest
import requests

from workspace_client import Client, WorkspaceError


def test_a_description_is_fetched_once_a_day(session, google, tmp_path):
    for _ in range(2):
        Client(session=session).api("drive")
    assert len(google.asked) == 2  # the directory and one description
    old = time.time() - 25 * 60 * 60
    for file in (tmp_path / "cache").iterdir():
        os.utime(file, (old, old))
    Client(session=session).api("drive")
    assert len(google.asked) == 4


def test_an_old_copy_is_better_than_none(session, google, tmp_path, monkeypatch, caplog):
    Client(session=session).api("drive")
    for file in (tmp_path / "cache").iterdir():
        os.utime(file, (0, 0))
    monkeypatch.setattr(google, "_describe", lost)
    assert Client(session=session).api("drive").files
    assert "using an old description of drive_v3" in caplog.text
    with pytest.raises(WorkspaceError, match="no description of gmail_v1 from Google"):
        Client(session=session).api("gmail")


def lost(*_):
    raise requests.ConnectionError("the line went dead")


def test_a_damaged_copy_is_fetched_again(session, tmp_path):
    Client(session=session).api("drive")
    (tmp_path / "cache" / "drive_v3.json").write_text("{")
    assert Client(session=session).api("drive").files


def test_it_works_where_nothing_can_be_kept(session, tmp_path):
    (tmp_path / "cache").write_text("a file, where the folder would be")
    assert Client(session=session).api("drive").files


def test_the_directory(client):
    names = [(one["name"], one["version"], one["preferred"]) for one in client.apis()]
    assert ("drive", "v2", False) in names
    assert ("drive", "v3", True) in names


def test_a_copy_of_something_else_is_fetched_again(session, tmp_path):
    (tmp_path / "cache").mkdir()
    for said in ("{}", "[]", "null", '{"a": 1}'):
        (tmp_path / "cache/directory.json").write_text(said)
        assert Client(session=session).apis()
