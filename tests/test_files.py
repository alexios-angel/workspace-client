"""Files on their way to Google and back."""

import os
import sys

import pytest
from stand_in import trouble

from workspace_client import ConnectionLost, Refused, WorkspaceError, transfer

LONG = bytes(range(256)) * 40


@pytest.fixture
def small(monkeypatch):
    """Pieces of 1,000 bytes, so that a short file takes several."""
    monkeypatch.setattr(transfer, "IN_ONE", 1000)
    monkeypatch.setattr(transfer, "PIECE", 1000)


def test_a_small_file_goes_in_one_request(client, google, tmp_path):
    (tmp_path / "a.docx").write_bytes(LONG)
    made = client.drive.files.create.upload(tmp_path / "a.docx", {"name": "A"})
    file = google.files[made["id"]]
    assert (file["name"], file["content"]) == ("A", LONG)
    assert file["mimeType"].endswith("wordprocessingml.document")
    assert len(google.calls) == 1


@pytest.mark.parametrize("size", [1001, 2000, 10240])
def test_a_long_file_goes_in_pieces(small, client, google, size):
    made = client.drive.files.create.upload(LONG[:size], {"name": "B"}, media_type="x/y")
    assert google.files[made["id"]]["content"] == LONG[:size]
    assert google.files[made["id"]]["mimeType"] == "x/y"


@pytest.mark.parametrize(
    "troubles",
    [
        [None, None, "late", None],
        [None, "lost", None],
        [None, trouble(503), trouble(503), None],
        [None, *["late", None] * 11],
    ],
)
def test_an_upload_goes_on_where_it_broke(small, client, google, troubles):
    google.troubles = troubles
    made = client.drive.files.create.upload(LONG)
    assert google.files[made["id"]]["content"] == LONG
    assert len(google.files) == 1


def test_an_upload_without_progress_ends(small, client, google):
    google.troubles = [None, *[trouble(503), None] * 9]
    with pytest.raises(Refused, match="503"):
        client.drive.files.create.upload(LONG)
    assert google.calls.count("PUT /upload/drive/v3/files") == 2 * transfer.TRIES - 1


def test_a_method_that_only_takes_a_file_whole(small, client, google):
    assert client.zoo.animals.photo.upload(LONG) == {"size": len(LONG)}
    assert len(google.calls) == 1


def test_a_file_that_is_not_there_or_shrinks(small, client, tmp_path):
    with pytest.raises(WorkspaceError, match="there is no file"):
        client.drive.files.create.upload(tmp_path / "none")
    path = tmp_path / "log"
    path.write_bytes(LONG)
    content = transfer.Content.of(path)
    path.write_bytes(LONG[:1500])
    with pytest.raises(WorkspaceError, match="became shorter"):
        content.read(1000, 1000)


def test_a_download_is_a_file(client, google, tmp_path):
    number = google.add("a", LONG)
    path = client.drive.files.get.download(tmp_path / "new" / "a.bin", fileId=number)
    assert path.read_bytes() == LONG
    assert google.calls == [f"GET /download/drive/v3/files/{number}"]
    assert [one.name for one in path.parent.iterdir()] == ["a.bin"]


def test_a_download_goes_on_where_it_broke(client, google, tmp_path, monkeypatch):
    monkeypatch.setattr(transfer, "READ", 1000)
    number = google.add("a", LONG)
    google.troubles = [("cut", 3500), ("cut", 10), "lost", ("cut", 4000)]
    path = client.drive.files.get.download(tmp_path / "a.bin", fileId=number)
    assert path.read_bytes() == LONG
    assert google.asked[-1].headers["Accept-Encoding"] == "identity"
    starts = [one.headers.get("Range") for one in google.asked[-4:]]
    assert starts == ["bytes=3000-"] * 3 + ["bytes=7000-"]


def test_an_export_begins_again(client, google, tmp_path, monkeypatch):
    monkeypatch.setattr(transfer, "READ", 2)  # so some of it is in the file when it breaks off
    number = google.add("Plan")
    google.troubles = [("cut", 5)]
    path = client.drive.files.export.download(tmp_path / "a", fileId=number, mimeType="x/y")
    assert path.read_bytes() == b"Plan as x/y"


def test_a_failed_download_leaves_the_old_file(client, google, tmp_path):
    path = tmp_path / "a.bin"
    path.write_bytes(b"old")
    google.troubles = [("cut", 0)] * 99
    with pytest.raises(ConnectionLost, match="broke off"):
        client.drive.files.get.download(path, fileId=google.add("a", LONG))
    assert path.read_bytes() == b"old"
    assert list(tmp_path.glob(".workspace-client*")) == []


@pytest.mark.skipif(sys.platform == "win32", reason="Windows has other permissions")
def test_a_replaced_file_keeps_its_permissions(client, google, tmp_path):
    path = tmp_path / "a.bin"
    path.touch(0o600)
    path.chmod(0o600)
    client.drive.files.get.download(path, fileId=google.add("a", LONG))
    assert os.stat(path).st_mode & 0o777 == 0o600  # noqa: PTH116


def test_two_versions_of_a_file_are_not_mixed(client, google, tmp_path, monkeypatch):
    monkeypatch.setattr(transfer, "READ", 1000)
    number = google.add("a", LONG)
    google.troubles = [("cut", 3500)]
    new = bytes(reversed(LONG))
    monkeypatch.setattr("time.sleep", lambda _: google.files[number].update(content=new))
    path = client.drive.files.get.download(tmp_path / "a.bin", fileId=number)
    assert path.read_bytes() == new


@pytest.mark.skipif(not hasattr(os, "geteuid") or os.geteuid() == 0, reason="root may do all")
def test_files_that_are_shut(client, google, tmp_path):
    (tmp_path / "shut").mkdir(0o500)
    (tmp_path / "secret").touch(0o000)
    with pytest.raises(WorkspaceError, match="cannot be written: Permission denied"):
        client.drive.files.get.download(tmp_path / "shut/a", fileId=google.add("a", LONG))
    with pytest.raises(WorkspaceError, match="cannot be read: Permission denied"):
        client.drive.files.create.upload(tmp_path / "secret")


def test_a_file_that_never_stays_the_same_is_given_up(client, google, tmp_path, monkeypatch):
    monkeypatch.setattr(transfer, "READ", 1000)
    number = google.add("a", LONG)
    google.troubles = [("cut", 3500)] * 50
    versions = iter(bytes([n]) * 9000 for n in range(99))
    monkeypatch.setattr("time.sleep", lambda _: google.files[number].update(content=next(versions)))
    with pytest.raises(WorkspaceError, match="changes faster than it arrives"):
        client.drive.files.get.download(tmp_path / "a.bin", fileId=number)
    assert len(google.asked) < 20


def test_what_only_one_answer_says_is_no_new_version():
    said = {"size": "9", "ETag": "a", "X-Goog-Hash": ""}
    assert not transfer._is_other(said, {"size": "9", "ETag": "", "X-Goog-Hash": "b"})
    assert transfer._is_other(said, {"size": "8", "ETag": "a", "X-Goog-Hash": ""})
