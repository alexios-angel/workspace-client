"""The command, as people use it."""

import io
import json
import subprocess
import sys

import pytest
from stand_in import DOCUMENT

from workspace_client import cli, sign_in

LONG = b"\x00\xff" * 500


def test_a_call(run, google):
    google.add("größe.txt")
    code, out, _ = run("drive", "files", "list", "--pageSize", 5, "--fields", "files(name)")
    assert (code, json.loads(out)["files"][0]["name"]) == (0, "größe.txt")
    assert "größe" in out


def test_help_comes_from_google(run, google):
    code, out, _ = run("drive", "files", "list", "--help")
    assert code == 0
    for part in ("--pageSize INTEGER", "up to 100%", "--all-pages", "The answer: FileList"):
        assert part in out
    assert "--all-pages" not in run("drive", "files", "get", "--help")[1]
    assert google.calls == []


@pytest.mark.parametrize(
    ("arguments", "said"),
    [
        (["drive"], "about  get\n  files  create, delete"),
        (["drive", "files"], "What files/{fileId} does."),
        (["drive", "File"], "list of User"),
        (["apis"], "drive:v2  Google Drive API\n  drive     Google Drive API"),
        (["apis", "MAIL"], "gmail  Google Gmail API"),
        (["sign-in"], "token: set up"),
        (["--help"], "+send      Send an email"),
        ([], "+send"),
        (["--version"], "workspace-client 0."),
    ],
)
def test_looking_around(run, google, arguments, said):
    code, out, _ = run(*arguments)
    assert (code, said in out) == (0, True), out
    assert google.calls == []


def test_looking_around_for_programs(run):
    assert json.loads(run("drive", "files", "--json")[1])[0] == "create"
    assert json.loads(run("apis", "zoo", "--json")[1])[0]["name"] == "zoo"
    assert json.loads(run("sign-in", "--json")[1])[1]["state"] == "not set up"


def test_every_page_is_a_line(run, google):
    for number in range(3):
        google.add(f"{number}")
    out = run("drive", "files", "list", "--all-pages", "--pageSize", 1)[1]
    assert [json.loads(line)["files"][0]["name"] for line in out.splitlines()] == ["0", "1", "2"]


def test_a_body(run, google, tmp_path, monkeypatch):
    (tmp_path / "body.json").write_text('{"name": "b"}')
    monkeypatch.setattr("sys.stdin", io.StringIO('{"name": "c"}'))
    for body in ('{"name": "a"}', f"@{tmp_path / 'body.json'}", "-"):
        assert run("drive", "files", "create", "--body", body)[0] == 0
    assert [one["name"] for one in google.files.values()] == ["a", "b", "c"]


def test_files(run, google, tmp_path):
    (tmp_path / "a.bin").write_bytes(LONG)
    out = run("drive", "files", "create", "--upload", tmp_path / "a.bin", "--supportsAllDrives")[1]
    number = json.loads(out)["id"]
    code, out, _ = run("drive", "files", "get", "--fileId", number, "--output", tmp_path / "b")
    assert (code, json.loads(out)) == (0, {"saved": str(tmp_path / "b")})
    assert (tmp_path / "b").read_bytes() == LONG


def test_a_file_on_standard_output(session, google, monkeypatch, capfdbinary):
    monkeypatch.setenv(sign_in.TOKEN, "good")
    monkeypatch.setattr("workspace_client.client.requests.Session", lambda: session)
    number = google.add("a", b"a\r\n\xff")
    assert cli.main(["drive", "files", "get", "--fileId", number, "--output", "-"]) == 0
    assert capfdbinary.readouterr().out == b"a\r\n\xff"


def test_a_dry_run_sends_nothing(run, google, tmp_path):
    code, out, _ = run("drive", "files", "create", "--body", '{"name": "a"}', "--dry-run")
    assert (code, json.loads(out)) == (
        0,
        {
            "method": "POST",
            "url": "https://www.googleapis.com/drive/v3/files",
            "body": {"name": "a"},
        },
    )
    mail = ["+send", "--to", "ada@example.com", "--subject", "Hi", "--text", "Hello"]
    assert "Subject: Hi" in json.loads(run(*mail, "--dry-run")[1])["content"]
    assert google.calls == []


def test_shortcuts(run, google, tmp_path):
    (tmp_path / "text").write_text("Hello")
    mail = ["+send", "--to", "ada@example.com", "--subject", "Hi", "--text-file"]
    assert run(*mail, tmp_path / "text")[0] == 0
    assert b"Hello" in google.emails[0]
    assert run(*mail, tmp_path / "none")[0] == 1
    number = google.add("Plan", kind=DOCUMENT)
    out = run("+download", number, tmp_path, "--as", "pdf")[1]
    assert json.loads(out) == {"saved": str(tmp_path / "Plan.pdf")}
    lines = run("+upload", tmp_path / "text", tmp_path / "text")[1].splitlines()
    assert [json.loads(line)["name"] for line in lines] == ["text", "text"]


@pytest.mark.parametrize(
    ("arguments", "code", "said"),
    [
        (["drve"], 2, "workspace-client: Google lists no API called drve. Did you mean drive?\n"),
        (["drive", "files", "get", "x"], 2, "drive.files.get is a method: there is no x in it"),
        (["drive", "files", "get"], 2, "required: --fileId"),
        (["drive", "files", "get", "--fileId", "x"], 1, "Google answered 404"),
        (["drive", "files", "create", "--body", "{"], 2, "--body has to be JSON"),
        (["drive", "files", "create", "--body", "@none"], 2, "--body has to be JSON"),
        (["drive", "files", "create", "--upload", "none"], 1, "there is no file none"),
        (["+fly"], 2, "there is no 'fly' here. There is: download, send, upload"),
        (["+send", "--subject", "x", "--text", "y"], 2, "nobody to go to"),
        (["+send", "--to", "jösé@example.com", "--subject", "x", "--text", "y"], 2, "like this"),
        (["+upload", "none"], 1, "nothing was sent, as there is no file none"),
        (["drive", "files", "create", "--body", ""], 2, "--body has to be JSON"),
        (["drive", "files", "create", "--body", '{"a": NaN}'], 2, "NaN is not a value in JSON"),
        (["drive", "files", "create", "--upload", ""], 1, "there is no file"),
        (["drive", "files", "get", "--fileId", "file1", "--output", ""], 1, "is a folder"),
        (["drive", "files", "list", "--orderBy", "\udcff"], 2, "this is no text in UTF-8"),
        (["drive", "files", "list", "--sign-in", "gcloud"], 1, "gcloud is not set up here"),
    ],
)
def test_what_is_wrong_is_one_line(run, arguments, code, said):
    got, out, error = run(*arguments)
    assert (got, out) == (code, "")
    assert said in error
    assert "Traceback" not in error
    assert error.startswith("usage:") or error.count("\n") == 1


def test_waiting_is_not_silent(run, google):
    google.troubles = [{"status": 503}]
    code, _, error = run("drive", "files", "list")
    assert code == 0
    assert "Google answered 503" in error
    assert "Trying again in" in error


def test_as_a_module():
    command = [sys.executable, "-m", "workspace_client", "--version"]
    done = subprocess.run(command, capture_output=True, text=True, timeout=60, check=True)
    assert done.stdout.startswith("workspace-client 0.")


def test_a_reader_that_has_enough(google):
    command = f"'{sys.executable}' -m workspace_client --help | true"
    done = subprocess.run(command, shell=True, capture_output=True, text=True, timeout=60)
    assert "Error" not in done.stderr


def test_files_and_pipes_get_utf_8(run, google, tmp_path, monkeypatch):
    google.add("Łódź")
    with (tmp_path / "out").open("w", encoding="cp1252") as file:
        monkeypatch.setattr("sys.stdout", file)
        assert run("drive", "files", "list")[0] == 0
    assert "Łódź" in (tmp_path / "out").read_text("utf-8")
