# workspace-client

Call any method of Google Drive, Gmail, Sheets, Docs, Calendar and Google's other APIs, from the shell
or from Python.

```sh
workspace-client drive files list --pageSize 5 --fields 'files(id,name)'
workspace-client +download https://docs.google.com/document/d/FILE_ID/edit report.pdf --as pdf
workspace-client +send --to ada@example.com --subject 'The report' --text 'Here it is.' --attach report.pdf
```

```python
from workspace_client import Client

google = Client()
for page in google.drive.files.list.pages(q="trashed = false", fields="files(id,name)"):
    for file in page["files"]:
        print(file["id"], file["name"])
```

Google publishes a description of each API. workspace-client reads it when you first use the API, so
every method is there, with its help, and nothing has to be updated when Google adds one.

## Is this the right tool?

- [google-api-python-client](https://github.com/googleapis/google-api-python-client) is Google's own
  Python library. It has batch calls, and its descriptions come with the package. Take it when you
  want Google's support.
- [gwscli](https://developers.google.com/workspace/guides/workspace-cli) is Google's own command, with
  a chosen set of jobs.
- [gws](https://github.com/googleworkspace/cli) is a command for every method, written in Rust.
- workspace-client is one small package that is both a command and a Python library. It takes any
  credentials that google-auth knows, service accounts included, goes on with uploads and downloads
  that broke off, and other packages can add to it.

## Install

You need Python 3.11 or newer and [uv](https://docs.astral.sh/uv/). Download this repository, and in its
folder run `uv tool install .` for the command. For your own project, run `uv add PATH`, where `PATH`
is this folder.

## Sign in

workspace-client keeps no passwords and has no sign-in of its own. It uses the first of these that is
set up. When one does not cover a method, it says so and goes on to the next, which may belong to
another account of yours. `--sign-in NAME` holds it to one, and a token that you give is never replaced:

| Name | How to set it up |
| --- | --- |
| `token` | Put an access token in the variable `WORKSPACE_CLIENT_TOKEN` |
| `gcloud` | Run `gcloud auth login --enable-gdrive-access`. It covers Google Drive. |
| `application-default` | For your own account and every service: make an OAuth client of the type "Desktop app" in a [Google Cloud project](https://console.cloud.google.com/auth/clients), switch on the APIs that you want there, and run the command below. For a service account: put the path of its key file in the variable `GOOGLE_APPLICATION_CREDENTIALS`. |

```text
gcloud auth application-default login --client-id-file=CLIENT.json \
  --scopes=https://www.googleapis.com/auth/gmail.modify,https://www.googleapis.com/auth/cloud-platform
```

gcloud wants the last scope there. `workspace-client sign-in` shows which ways are set up, and
`--sign-in NAME` uses only that one.

## The command

`workspace-client API [RESOURCE ...] METHOD [options]` calls a method. Its names and options are the ones in
[Google's reference](https://developers.google.com/workspace/products), and you can look them up here:

```sh
workspace-client apis calendar             # Google's APIs with this word
workspace-client drive files               # the methods of a resource
workspace-client drive files list --help   # what a method takes and returns
workspace-client drive File                # the fields of one of the API's types
```

Beside a method's own options there are these, each where it makes sense:

| Option | What it does |
| --- | --- |
| `--body JSON` | What to send: JSON, `@FILE`, or `-` for standard input |
| `--upload FILE` | The file to upload |
| `--output FILE` | Where to save what a method downloads or exports. `-` is standard output. |
| `--all-pages` | Every page, one line of JSON for each |
| `--dry-run` | Shows what would be sent, and sends nothing |
| `--sign-in NAME` | Uses only this way to sign in |

The answer is JSON on standard output, and all else goes to standard error. The exit code is 0 when it
worked, 1 when it did not, and 2 when the command was typed wrong.

Shortcuts do common jobs. `workspace-client +NAME --help` tells more:

| Shortcut | What it does |
| --- | --- |
| `+download` | Fetches a file by its link or ID. A Google document becomes a `docx`, `pdf`, `md` or other file. |
| `+upload` | Puts files into Google Drive |
| `+send` | Sends an email with attachments, or keeps it as a draft with `--draft` |

## From Python

```python
from workspace_client import Client, Refused

google = Client()
folder = {"name": "Reports", "mimeType": "application/vnd.google-apps.folder"}
made = google.drive.files.create(folder, fields="id")
google.drive.files.create.upload("report.pdf", {"name": "Report", "parents": [made["id"]]})
try:
    google.drive.files.get.download("copy.pdf", fileId="no-such-file")
except Refused as error:
    print(error.status, error)
```

- `method(body, name=value)` calls a method and returns the answer as Python data.
- `method.pages(...)` gives page after page.
- `method.upload(source, body, ...)` sends a file or bytes.
- `method.download(target, ...)` saves a file. The old one is replaced only when the new one is whole.

`Client(credentials)` takes any credentials from
[google-auth](https://googleapis.dev/python/google-auth/latest/). `google.api("admin:directory_v1")`
gives an API that has several versions. Everything that can go wrong is a `WorkspaceError`.

## Good to know

- **It does what you ask.** `drive files delete` deletes at once and not into the trash. Try a new command
  with `--dry-run`.
- **Some things are tried again.** When Google says that it was asked too much, a call waits and is sent
  again. After a lost connection only calls that change nothing are. For the others the message says
  that it may have happened or not.
- **The OAuth client is yours**, and so are your duties under
  [Google's terms for its APIs](https://developers.google.com/terms). Never publish its file.
- **A value that starts with a minus** is written with an equals sign: `--id=-abc`.
- **Exports** are limited to 10 MB by Google. Other downloads are not.
- **Threads:** give each its own `Client`.
- This project is not made or endorsed by Google.

## More

[docs/architecture.md](docs/architecture.md) says how it works, and [docs/extending.md](docs/extending.md)
how to add a way to sign in or a shortcut from a package of your own.
[CONTRIBUTING.md](CONTRIBUTING.md) says how to change it.
