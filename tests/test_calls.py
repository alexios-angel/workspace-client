"""From a dotted name and parameters to what Google gets."""

import json
from urllib.parse import parse_qs, urlsplit

import pytest

from workspace_client import Client, DryRun, WorkspaceError, WrongCall


def last(google):
    request = google.asked[-1]
    return request, parse_qs(urlsplit(request.url).query)


def test_an_answer_is_what_the_json_holds(client, google):
    number = google.add("plan.txt")
    assert client.drive.files.get(fileId=number)["name"] == "plan.txt"
    assert client.drive.files.delete(fileId=number) is None
    assert google.files == {}


def test_parameters_go_into_the_address(client, google):
    client.drive.files.list(pageSize=5, spaces=["a", "b"], from_="x", pageToken=None, fields="f(g)")
    request, query = last(google)
    assert query == {"pageSize": ["5"], "spaces": ["a", "b"], "from": ["x"], "fields": ["f(g)"]}
    assert request.headers["User-Agent"].startswith("workspace-client/")
    client.drive.files.create({"name": "n"}, supportsAllDrives=True)
    request, query = last(google)
    assert (json.loads(request.body), query) == ({"name": "n"}, {"supportsAllDrives": ["true"]})


@pytest.mark.parametrize(
    ("call", "address"),
    [
        (lambda c: c.drive.files.delete(fileId="a/b ?#"), "drive/v3/files/a%2Fb%20%3F%23"),
        (lambda c: c.zoo.animals.get(name="cages/a b"), "v1/cages/a%20b"),
        (lambda c: c.zoo.animals.get(name="cages/a", **{"sort.by": 1}), "v1/cages/a?sort.by=1"),
        (lambda c: c.gmail.users.messages.import_({}, userId="me"), "users/me/messages/import"),
        (lambda c: c.zoo.animals["well-fed"](), "v1/fed"),
        (lambda c: c.zoo.animals.query.stop(), "v1/stop"),  # query is a method and a resource
        (lambda c: c.api("drive:v2").files.list(), "drive/v3/files"),
    ],
)
def test_the_address_is_the_one_that_google_describes(session, call, address):
    with pytest.raises(DryRun) as stopped:
        call(Client(session=session, dry_run=True))
    assert stopped.value.call.url.endswith(address)


@pytest.mark.parametrize(
    ("call", "said"),
    [
        (lambda c: c.drive.files.list(pageSiz=5), r"no parameter pageSiz\. Did you mean pageSize"),
        (lambda c: c.drive.files.get(), "drive.files.get needs fileId"),
        (lambda c: c.drive.files.get(fileId=None), "needs fileId"),
        (lambda c: c.drive.files.get(fileId=""), "fileId cannot be ''"),
        (lambda c: c.drive.files.delete(fileId=".."), "fileId cannot be '..'"),
        (lambda c: c.drive.files.list({"a": 1}), "drive.files.list takes no body"),
        (lambda c: c.drive.files.list.upload(b""), "drive.files.list takes no file"),
        (lambda c: c.drive.files.list.download("x"), "drive.files.list has no file to fetch"),
        (lambda c: next(c.drive.files.get.pages(fileId="x")), "gives one answer, and no pages"),
        (lambda c: c.zoo.animals.get(name="me"), "name has to look like cages/"),
        (lambda c: c.zoo.animals.get(name="cages/a/b"), "name has to look like cages/"),
        (lambda c: c.zoo.animals.get(name="cages/.."), "name cannot be 'cages/..'"),
        (lambda c: c.api("drve"), r"no API called drve\. Did you mean drive"),
        (lambda c: c.api("drive:v9"), "drive has no version v9. It has: v2, v3"),
        (lambda c: c.drive["fils"], r"drive has no fils\. Did you mean files"),
        (lambda c: c.drive.files.get["x"], "drive.files.get is a method"),
    ],
)
def test_what_does_not_fit_the_description_is_not_sent(client, google, call, said):
    with pytest.raises(WrongCall, match=said):
        call(client)
    assert google.calls == []


def test_a_wrong_name_is_an_attribute_error(client):
    assert not hasattr(client.drive, "fils")
    assert not hasattr(client, "drve")
    with pytest.raises(AttributeError, match="Did you mean files"):
        _ = client.drive.fils


def test_looking_around(client, google):
    assert {"files", "about"} <= set(dir(client.drive))
    assert "What files/{fileId} does." in repr(client.drive.files)
    said = repr(client.drive.files.create)
    assert "The name of the file" in said
    assert "Google's own" not in said.partition("The answer")[0]  # nobody can set that
    assert "list of string" in repr(client.drive.files.list)
    assert "names with string" in repr(client.zoo.animals.get)
    assert "any object" in repr(client.zoo.animals.tame)
    assert google.calls == []


def test_every_page(client, google):
    for number in range(5):
        google.add(f"{number}.txt")
    pages = client.drive.files.list.pages(pageSize=2)
    assert [len(page["files"]) for page in pages] == [2, 2, 1]


def test_pages_with_fields_that_forget_the_token(client, google):
    for number in range(3):
        google.add(f"{number}.txt")
    assert len(list(client.drive.files.list.pages(pageSize=1, fields="files(id)"))) == 3


def test_pages_that_are_asked_for_in_the_body(client):
    pages = client.zoo.animals.query.pages({"size": 1})
    assert [page["animals"] for page in pages] == [["ant"], ["bee"]]


def test_a_json_file_is_a_file(client, google):
    number = google.add("data.json", b'{"a": 1}')
    google.troubles = [
        {"status": 200, "said": b'{"a": 1}', "headers": {"Content-Type": "application/json"}}
    ]
    assert client.drive.files.get(fileId=number, alt="media") == b'{"a": 1}'
    assert client.drive.files.export(fileId=number, mimeType="x/y") == b"data.json as x/y"


def test_a_key_or_an_open_method_needs_no_sign_in(session, google):
    client = Client(session=session)
    assert client.drive.files.list(key="public") == {"files": []}
    assert client.zoo.open() == {"names": {}}
    assert not any("Authorization" in one.headers for one in google.asked)


@pytest.mark.parametrize(
    "root", ["https://evil.example/", "https://evilgoogleapis.com/", "http://www.googleapis.com/"]
)
def test_the_sign_in_goes_to_google_only(client, google, monkeypatch, root):
    monkeypatch.setitem(client.drive._place.api, "rootUrl", root)
    with pytest.raises(WorkspaceError, match="your sign-in is not sent to"):
        client.drive.files.list()
    assert google.calls == []
