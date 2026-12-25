"""The ways to sign in, one by one and in turn."""

import json
import sys
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from google.oauth2.credentials import Credentials
from stand_in import DRIVE, MAIL

from workspace_client import Client, NotSignedIn, plugins, sign_in
from workspace_client.errors import WorkspaceError

GCLOUD = """
import json, sys
assert sys.argv[1:] == ["config", "config-helper", "--format=json", "--min-expiry=10m"]
said = {said!r}
if isinstance(said, str):
    sys.exit(said)
print(json.dumps(said))
"""


@pytest.fixture
def gcloud(monkeypatch, tmp_path):
    """Put a gcloud on this computer that says what it is told to."""

    def install(said):
        program = tmp_path / "gcloud.py"
        program.write_text("import argparse\n" + GCLOUD.replace("{said!r}", repr(said)))
        monkeypatch.setattr(sign_in.shutil, "which", lambda name: sys.executable)
        monkeypatch.setattr(sign_in, "GCLOUD", [str(program), *ORIGINAL])

    return install


ORIGINAL = sign_in.GCLOUD


def helper(token="good", minutes=60):
    ends = datetime.now(UTC) + timedelta(minutes=minutes)
    return {"credential": {"access_token": token, "token_expiry": f"{ends:%Y-%m-%dT%H:%M:%SZ}"}}


def person(folder, refresh_token="mine"):
    """The file that `gcloud auth application-default login` leaves."""
    folder.mkdir()
    said = {"type": "authorized_user", "client_id": "c", "client_secret": "s"}
    said["refresh_token"] = refresh_token
    (folder / "application_default_credentials.json").write_text(json.dumps(said))


@pytest.mark.parametrize("name", sign_in.names())
def test_every_way_keeps_the_contract(name):
    way = sign_in.load(name)
    assert way() is None  # nothing is set up here
    assert sign_in.advice(way)


def test_the_token(session, monkeypatch):
    monkeypatch.setenv(sign_in.TOKEN, "good")
    assert Client(session=session).drive.files.list() == {"files": []}


def test_gcloud(session, gcloud):
    gcloud(helper())
    assert Client(session=session).drive.files.list() == {"files": []}


def test_gcloud_is_asked_again_when_its_token_ends(session, google, gcloud):
    gcloud(helper(minutes=1))
    client = Client(session=session)
    client.drive.files.list()
    google.tokens = {"newer": {DRIVE}}
    gcloud(helper("newer"))
    assert client.drive.files.list() == {"files": []}


def test_gcloud_in_trouble_says_why(session, gcloud, caplog):
    gcloud("ERROR: There was a problem refreshing your tokens")
    with pytest.raises(NotSignedIn, match="not signed in to Google on this computer"):
        Client(session=session).drive.files.list()
    assert "problem refreshing your tokens" in caplog.text


def test_gcloud_without_an_account_is_not_set_up(gcloud, caplog):
    gcloud("ERROR: You do not currently have an active account selected.")
    assert sign_in.from_gcloud() is None


def test_a_person_with_application_default_credentials(session, tmp_path):
    person(tmp_path / "gcloud")
    assert Client(session=session).drive.files.list() == {"files": []}


def test_a_sign_in_that_ended(session, tmp_path):
    person(tmp_path / "gcloud", "ended")
    with pytest.raises(NotSignedIn, match="application-default no longer works"):
        Client(session=session).drive.files.list()


def test_a_service_account_asks_for_the_scope(session, google, key_file, monkeypatch):
    monkeypatch.setenv("GOOGLE_APPLICATION_CREDENTIALS", str(key_file))
    client = Client(session=session)
    client.drive.files.list()
    client.drive.files.list()
    assert sum("oauth2" in one.url for one in google.asked) == 1
    found: Any = client._sign_in.credentials([MAIL, DRIVE])
    assert list(found.scopes) == [MAIL]
    chosen: Any = Client(scopes=["a", "b"])._sign_in.credentials([MAIL])
    assert list(chosen.scopes) == ["a", "b"]


def test_a_wrong_key_file_says_so(session, monkeypatch, tmp_path, caplog):
    monkeypatch.setenv("GOOGLE_APPLICATION_CREDENTIALS", str(tmp_path / "none.json"))
    with pytest.raises(NotSignedIn):
        Client(session=session).drive.files.list()
    assert "none.json was not found" in caplog.text


def test_the_next_way_is_tried_when_a_scope_is_missing(session, google, gcloud, tmp_path):
    google.tokens["narrow"] = {DRIVE}
    gcloud(helper("narrow"))
    person(tmp_path / "gcloud")
    client = Client(session=session)
    client.gmail.users.messages.send.upload(
        b"To: ada@example.com\r\n\r\nHi", media_type="message/rfc822", userId="me"
    )
    assert client._sign_in.name == "application-default"


def test_a_way_that_is_named_is_the_only_one(session, google, gcloud, tmp_path):
    google.tokens["narrow"] = {DRIVE}
    gcloud(helper("narrow"))
    person(tmp_path / "gcloud")
    with pytest.raises(WorkspaceError, match=f"needs one of these scopes: {MAIL}"):
        Client(session=session, sign_in="gcloud").gmail.users.drafts.create.upload(b"", userId="me")
    with pytest.raises(NotSignedIn, match="sign-in token is not set up here"):
        Client(session=session, sign_in="token").drive.files.list()
    with pytest.raises(WorkspaceError, match=r"no 'vault' here\. There is: application-"):
        Client(session=session, sign_in="vault").drive.files.list()


class Entry:
    """An entry point of a package that somebody else wrote."""

    def __init__(self, name, found):
        self.name, self.value, self._found = name, "their.package:thing", found

    def load(self):
        if isinstance(self._found, Exception):
            raise self._found
        return self._found


def test_an_added_way_comes_before_gclouds(session, monkeypatch, caplog):
    def vault():
        """Ask the vault."""
        return Credentials("good")

    added = [Entry("vault", vault), Entry("broken", ImportError("no such module"))]
    real = plugins.entry_points

    def entry_points(group, name=None):
        found = [*real(group=group), *(added if "sign" in group else [])]
        return [one for one in found if name in (None, one.name)]

    monkeypatch.setattr(plugins, "entry_points", entry_points)
    assert sign_in.names() == ["token", "broken", "vault", "gcloud", "application-default"]
    client = Client(session=session)
    assert client.drive.files.list() == {"files": []}
    assert client._sign_in.name == "vault"
    assert "broken, from their.package:thing, does not load: ImportError" in caplog.text


@pytest.mark.parametrize("token", ["s3cret\nX", "s3cret X", "s3crét"])
def test_a_token_is_never_shown(session, google, monkeypatch, token):
    monkeypatch.setenv(sign_in.TOKEN, token)
    with pytest.raises(NotSignedIn, match="is no access token") as told:
        Client(session=session, sign_in="token").drive.files.list()
    with pytest.raises(NotSignedIn, match="is no access token") as told_too:
        Client(Credentials("s3cret\nX"), session=session).drive.files.list()
    assert "s3cr" not in f"{told.value} {told_too.value}"
    assert google.calls == []


def test_a_token_that_was_given_is_not_replaced(session, google, monkeypatch, tmp_path):
    google.tokens["narrow"] = {MAIL}
    monkeypatch.setenv(sign_in.TOKEN, "narrow")
    person(tmp_path / "gcloud")
    number = google.add("precious")
    with pytest.raises(WorkspaceError, match="needs one of these scopes"):
        Client(session=session).drive.files.delete(fileId=number)
    assert number in google.files


@pytest.mark.parametrize("said", ["[1]", "{}", "no JSON", '{"credential": null}'])
def test_a_gcloud_that_says_something_else(gcloud, monkeypatch, said):
    monkeypatch.setattr(sign_in.json, "loads", json.loads)
    done = sign_in.subprocess.CompletedProcess([], 0, said, "")
    monkeypatch.setattr(sign_in.shutil, "which", lambda name: name)
    monkeypatch.setattr(sign_in.subprocess, "run", lambda *_, **__: done)
    with pytest.raises(NotSignedIn, match="gcloud gave no token, but something else"):
        sign_in.from_gcloud()


def test_an_added_way_can_go_wrong_in_any_manner(monkeypatch):
    def vault():
        raise FileNotFoundError("nofile")

    monkeypatch.setattr(sign_in, "load", lambda name: vault)
    with pytest.raises(NotSignedIn, match="vault does not work: FileNotFoundError: nofile"):
        sign_in.ask("vault")


def test_a_damaged_token_is_not_replaced_either(session, google, monkeypatch, tmp_path):
    monkeypatch.setenv(sign_in.TOKEN, "mine\nX")
    person(tmp_path / "gcloud")
    number = google.add("precious")
    with pytest.raises(NotSignedIn, match="is no access token"):
        Client(session=session).drive.files.delete(fileId=number)
    assert number in google.files
