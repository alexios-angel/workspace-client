"""The documents say what is true."""

import json
import re
import shlex
import tomllib
from pathlib import Path

import pytest
from documents import ROOT, blocks, example

from workspace_client import Client, plugins, shortcuts, sign_in

README = (ROOT / "README.md").read_text("utf-8")


@pytest.fixture
def report(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "report.pdf").write_bytes(b"%PDF")


@pytest.mark.parametrize("line", "".join(blocks("README.md", "sh")).splitlines())
def test_every_command_works(run, google, report, line):
    google.files["FILE_ID"] = {
        "id": "FILE_ID",
        "name": "Plan",
        "mimeType": "application/vnd.google-apps.document",
        "content": b"",
    }
    program, *arguments = shlex.split(line, comments=True)
    if "+download" in arguments:  # the next command sends what this one fetches
        Path("report.pdf").unlink()
    code, out, error = run(*arguments)
    assert (program, code) == ("workspace-client", 0), error
    assert out


def test_the_first_python_example(client, google, monkeypatch, capsys):
    google.add("a.txt")
    monkeypatch.setattr("workspace_client.Client", lambda: client)
    exec(blocks("README.md", "python")[0], {})
    assert capsys.readouterr().out == "file1 a.txt\n"


def test_the_second_python_example(client, google, monkeypatch, capsys, report):
    monkeypatch.setattr("workspace_client.Client", lambda: client)
    exec(blocks("README.md", "python")[1], {})
    assert [one["name"] for one in google.files.values()] == ["Reports", "Report"]
    assert capsys.readouterr().out.startswith("404 drive.files.get: Google answered 404")


def test_every_way_and_shortcut_has_a_row():
    rows = re.findall(r"^\| `([^`]+)` \|", README, re.MULTILINE)
    assert set(sign_in.names()) <= set(rows)
    assert {f"+{name}" for name in shortcuts.names()} == {row for row in rows if row[0] == "+"}


def test_every_option_has_a_row(run):
    shown = " ".join(run("drive", "files", name, "--help")[1] for name in ("create", "get", "list"))
    ours = set(re.findall(r"^\| `(--[a-z-]+)", README, re.MULTILINE))
    assert ours <= set(re.findall(r"--[a-z-]+", shown))


def test_the_sign_in_of_the_guide(monkeypatch, tmp_path, key_file, session, google):
    monkeypatch.setenv("COMPANY_KEY", "")
    way = example("docs/extending.md", 0)["as_person"]
    assert way() is None
    assert "COMPANY_PERSON" in sign_in.advice(way)
    monkeypatch.setenv("COMPANY_KEY", str(key_file))
    monkeypatch.setenv("COMPANY_PERSON", "ada@example.com")
    assert Client(way(), session=session).drive.files.list() == {"files": []}


def test_the_shortcut_of_the_guide(run, google, monkeypatch):
    real = plugins.load
    sheet = example("docs/extending.md", 1)["Sheet"]
    monkeypatch.setattr(
        plugins, "load", lambda group, name: sheet if name == "sheet" else real(group, name)
    )
    code, out, error = run("+sheet", "ID", "Sheet1!A1:C9")
    assert code == 0, error
    assert out.count("\n") >= 1
    dry = json.loads(run("+sheet", "ID", "Sheet1!A1:C9", "--dry-run")[1])
    assert dry["url"].startswith("https://sheets.googleapis.com/v4/spreadsheets/ID/values/")


def test_the_client_for_tests_of_the_guide(google):
    made = example("docs/extending.md", 2)["client_for_tests"](google)
    google.tokens = {"a token": google.tokens["good"]}
    assert made.drive.files.list() == {"files": []}


def test_the_entry_points_are_written_as_in_the_guide():
    group = tomllib.loads(blocks("docs/extending.md", "toml")[0])["project"]["entry-points"]
    assert list(group) == [sign_in.GROUP, shortcuts.GROUP]


@pytest.mark.parametrize("path", ["README.md", "CONTRIBUTING.md", "docs/extending.md"])
def test_links_inside_the_repository(path):
    links = re.findall(r"\]\((?!https?:)([^)#]+)", (ROOT / path).read_text("utf-8"))
    assert links
    assert [one for one in links if not ((ROOT / path).parent / one).exists()] == []
