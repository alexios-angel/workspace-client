# Adding to workspace-client

A package of your own can add ways to sign in and shortcuts. What comes with workspace-client is
added in the same way.

## A way to sign in

It is a function that takes nothing. It returns credentials from google-auth, or `None` when it is not
set up on this computer. Its docstring is shown by `workspace-client sign-in`, so it says how to set
it up. This one is for a service account that may act for the people of a company:

```python
import os

from google.oauth2 import service_account

SCOPES = ["https://www.googleapis.com/auth/drive"]


def as_person():
    """Put a key file in COMPANY_KEY, and the address of the person to act for in COMPANY_PERSON."""
    key, person = os.environ.get("COMPANY_KEY"), os.environ.get("COMPANY_PERSON")
    if not (key and person):
        return None
    return service_account.Credentials.from_service_account_file(key, scopes=SCOPES, subject=person)
```

When something is wrong, such as a file that is not there, any exception will do: its text is shown,
and the next way is tried.

Added ways are tried after `token` and before `gcloud`.

## A shortcut

It is a class with two methods. The first line of its docstring is its help. This one prints cells of
a sheet as CSV:

```python
import csv
import io

from workspace_client import Shortcut


class Sheet(Shortcut):
    """Print cells of a Google sheet as CSV."""

    def options(self, parser):
        parser.add_argument("sheet", help="its ID, from its link")
        parser.add_argument("cells", help="such as 'Sheet1!A1:C9'")

    def run(self, client, options):
        found = client.sheets.spreadsheets.values.get(
            spreadsheetId=options.sheet, range=options.cells
        )
        out = io.StringIO()
        csv.writer(out, lineterminator="\n").writerows(found.get("values", []))
        return out.getvalue().rstrip("\n")
```

`run` returns what to print: text as it is, and all else as JSON. An iterator is printed as it goes. When something is wrong, raise a
`WorkspaceError`. `--dry-run` and `--sign-in` work without any code of yours.

## Telling workspace-client about them

Name both in the `pyproject.toml` of your package:

```toml
[project]
name = "company-google"
version = "1.0"
dependencies = ["workspace-client"]

[project.entry-points."workspace_client.sign_ins"]
company = "company_google:as_person"

[project.entry-points."workspace_client.shortcuts"]
sheet = "company_google:Sheet"

[build-system]
requires = ["uv_build>=0.12,<0.13"]
build-backend = "uv_build"
```

The code goes into `src/company_google/__init__.py`.

Install it beside the command with `uv tool install ./workspace-client --with ./company-google`, where
both are folders on your computer. Then
`workspace-client +sheet SHEET_ID 'Sheet1!A1:C9'` works, and `workspace-client sign-in` lists `company`.

A package that does not load is named in a warning, and the others go on working.

## A test for yours

A `requests` session takes the place of the network:

```python
import requests
from google.oauth2.credentials import Credentials

from workspace_client import Client


def client_for_tests(adapter):
    session = requests.Session()
    session.mount("https://", adapter)
    return Client(Credentials("a token"), session=session)
```

`tests/stand_in.py` in this repository is such an adapter.

## A file format

The endings that `+download --as` and uploads know are rows of a table in
[`media.py`](../src/workspace_client/media.py). A new one is a new row there.
