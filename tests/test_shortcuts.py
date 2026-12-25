"""The shortcuts, from Python."""

import argparse
from email import message_from_bytes, policy
from typing import Any

import pytest
from stand_in import DOCUMENT, DOCX

from workspace_client import Client, DryRun, Shortcut, WorkspaceError, WrongCall, shortcuts
from workspace_client.shortcuts.drive import download, file_id, upload
from workspace_client.shortcuts.gmail import compose, send

EXAMPLES = {
    "send": ["--to", "ada@example.com", "--subject", "Hi", "--text", "Hello"],
    "download": ["file1"],
    "upload": [__file__],
}


@pytest.mark.parametrize("name", shortcuts.names())
def test_every_shortcut_keeps_the_contract(name, session, google):
    shortcut = shortcuts.load(name)
    assert isinstance(shortcut, Shortcut)
    assert type(shortcut).__doc__
    parser = argparse.ArgumentParser()
    shortcut.options(parser)
    with pytest.raises(DryRun):
        client = Client(session=session, dry_run=True)
        done: Any = shortcut.run(client, parser.parse_args(EXAMPLES[name]))
        list(done)
    assert google.calls == []


def test_an_email_arrives_as_it_was_written(client, google, tmp_path):
    (tmp_path / "größe.pdf").write_bytes(b"%PDF")
    message = compose(
        "Grüße",
        "Hallo Ada",
        to=["Ada <ada@example.com>", "bob@example.com"],
        bcc=["eve@example.com"],
        html="<p>Hallo Ada</p>",
        attach=[tmp_path / "größe.pdf"],
    )
    assert send(client, message) == {"id": "mail1"}
    email = message_from_bytes(google.emails[0], policy=policy.default)
    assert (email["Subject"], email["To"]) == ("Grüße", "Ada <ada@example.com>, bob@example.com")
    assert email["Bcc"] == "eve@example.com"
    plain, html = email.get_body(["plain"]), email.get_body(["html"])
    assert plain
    assert html
    assert plain.get_content().strip() == "Hallo Ada"
    assert html.get_content().strip() == "<p>Hallo Ada</p>"
    attached = next(email.iter_attachments())
    assert (attached.get_filename(), attached.get_content()) == ("größe.pdf", b"%PDF")


def test_a_draft_needs_nobody_to_go_to(client, google):
    send(client, compose("Hi", "Later"), draft=True)
    assert (len(google.drafts), google.emails) == (1, [])
    with pytest.raises(WrongCall, match="nobody to go to"):
        send(client, compose("Hi", "Now"))


def test_a_subject_cannot_add_receivers(client):
    with pytest.raises(WrongCall, match="cannot be sent like this"):
        compose("Hi\nBcc: eve@example.com", "Hello", to=["ada@example.com"])


def test_an_upload_has_its_name_and_folder(client, google, tmp_path):
    (tmp_path / "a.csv").write_text("a,b")
    made = upload(client, tmp_path / "a.csv", "https://drive.google.com/drive/folders/F-1?usp=x")
    file = google.files[made["id"]]
    assert (file["name"], file["mimeType"]) == ("a.csv", "text/csv")
    assert file["about"]["parents"] == ["F-1"]


def test_a_download_has_its_name(client, google, tmp_path):
    number = google.add("notes.txt", b"Hello")
    assert download(client, number, tmp_path) == tmp_path / "notes.txt"
    assert (tmp_path / "notes.txt").read_bytes() == b"Hello"
    with pytest.raises(WorkspaceError, match="is there already"):
        download(client, number, tmp_path)
    assert download(client, number, tmp_path / "b.txt").read_bytes() == b"Hello"
    with pytest.raises(WrongCall, match="is no Google document"):
        download(client, number, tmp_path / "c", "pdf")


def test_a_google_document_is_exported(client, google, tmp_path):
    number = google.add("Plan", kind=DOCUMENT)
    assert download(client, number, tmp_path).name == "Plan.docx"
    assert (tmp_path / "Plan.docx").read_text() == f"Plan as {DOCX}"
    assert download(client, number, tmp_path, "pdf").name == "Plan.pdf"
    with pytest.raises(WrongCall, match="Plan comes as docx, pdf, but not as xlsx"):
        download(client, number, tmp_path, "xlsx")


def test_a_folder_is_not_exported_and_a_shortcut_is_followed(client, google, tmp_path):
    folder = google.add("Stuff", kind="application/vnd.google-apps.folder")
    with pytest.raises(WorkspaceError, match="Stuff is a folder, which Google does not export"):
        download(client, folder, tmp_path)
    number = google.add("real.txt", b"Hello")
    kind = "application/vnd.google-apps.shortcut"
    link = google.add("link", kind=kind, shortcutDetails={"targetId": number})
    assert download(client, link, tmp_path).name == "real.txt"


@pytest.mark.parametrize(
    ("name", "file"),
    [
        ("../../evil", "_.._evil"),
        ("a/b\\c:d", "a_b_c_d"),
        ("..", "file"),
        (" x. ", "x"),
        ("Ж" * 200 + ".txt", "Ж" * 118 + ".txt"),
    ],
)
def test_a_name_cannot_lead_out_of_the_folder(client, google, tmp_path, name, file):
    path = download(client, google.add(name, b"x"), tmp_path)
    assert path == tmp_path / file


@pytest.mark.parametrize(
    "link",
    [
        "https://docs.google.com/document/d/1Ab-c_9/edit#heading=h.1",
        "https://drive.google.com/file/d/1Ab-c_9/view?usp=sharing",
        "https://drive.google.com/open?id=1Ab-c_9",
        "https://drive.google.com/drive/u/0/folders/1Ab-c_9",
        "docs.google.com/document/d/1Ab-c_9/edit",
        "1Ab-c_9",
    ],
)
def test_links(link):
    assert file_id(link) == "1Ab-c_9"


def test_a_link_to_something_else():
    with pytest.raises(WrongCall, match="there is no file ID in"):
        file_id("https://example.com/")


def test_what_is_attached_keeps_its_kind(tmp_path):
    for name in ("table.csv.gz", "old.eml"):
        (tmp_path / name).write_bytes(b"x")
    message = compose("Hi", "Two", attach=[tmp_path / "table.csv.gz", tmp_path / "old.eml"])
    kinds = [one.get_content_type() for one in message.iter_attachments()]
    assert kinds == ["application/gzip", "application/octet-stream"]
