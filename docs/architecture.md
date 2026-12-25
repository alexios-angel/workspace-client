# How workspace-client is built

```text
cli.py            the command: words become a method, its description becomes options
shortcuts/        jobs that take several calls: gmail.py, drive.py
   |
client.py         Client: the way in, from Python
   |
resources.py      Resource and Method: `drive.files.list` as Python objects
   |     \
   |      transfer.py     uploads and downloads that go on where they broke
   |
description.py    Place: one spot in a description, and the Call that it makes
discovery.py      fetches Google's descriptions, and keeps them for a day
   |
transport.py      sends a Call: signs it, waits, tries again, turns errors into exceptions
   |
sign_in.py        the ways to sign in, tried in order
   |
call.py           Call: one request, as plain data
plugins.py        finds what this package and others offer
errors.py         what can go wrong

words.py          the texts of the help
media.py          file endings and media types
```

A file imports only what is below it. Everything a user may rely on is in
`workspace_client/__init__.py`.

## What happens in a call

`client.drive.files.list(pageSize=5)`:

1. `client.drive` fetches the description of the API, or takes the copy on the disk. A copy is good for
   a day. When Google cannot be reached, an older one is used, with a warning.
2. `.files.list` steps through the description. A wrong name fails here and suggests the right one.
3. The parameters are checked against the description and become a `Call`. Nothing was sent so far, so
   a mistake costs nothing. A dry run stops here.
4. `Transport.send` signs the call and sends it.

## What is tried again

| What happened | Calls that change nothing (GET, PUT) | Other calls |
| --- | --- | --- |
| Google says that it was asked too much | yes | yes, because it did nothing |
| The connection was lost, or Google had an error | yes | no: it may have been done |
| The token had ended | once, with a new one | once, with a new one |
| The sign-in does not cover the method | with the next way that is set up, and a message that says so. A token that you gave is never replaced | the same |

A large upload goes in pieces. After a loss Google is asked how much has arrived, and the upload goes
on from there. A download asks for the part that is missing. It is written beside the target and takes
its place at the end. When Google has a new version of the file by then, the download begins again.

## Where the token goes

The descriptions say where to send a call, and they come over the network. So the sign-in is added
only to requests that go to `https://*.googleapis.com`, whatever a description says. Tokens are never
written to the disk or into a message.

## The tests

`tests/stand_in.py` is a small Google. It sits where `requests` meets the network, so all of this
package is run for real. `uv run pytest -m network` checks the descriptions that Google publishes
today; it needs no account.
