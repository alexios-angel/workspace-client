"""Files to and from Google Drive, by the link that you have or by their ID."""

from __future__ import annotations

import re
from argparse import ArgumentParser, Namespace
from pathlib import Path
from typing import TYPE_CHECKING, Any
from urllib.parse import parse_qs, urlsplit

from workspace_client.errors import WorkspaceError, WrongCall
from workspace_client.media import FORMATS
from workspace_client.shortcuts import Shortcut

if TYPE_CHECKING:
    from workspace_client.client import Client

GOOGLES = "application/vnd.google-apps."  # what the types of Google's own documents begin with
FIRST = ("docx", "xlsx", "pptx", "svg", "json", "pdf")  # what they become when nobody chooses
FORBIDDEN = re.compile(r'[<>:"/\\|?*\x00-\x1f]')  # in the names of files, on one system or other

LONGEST = 240  # bytes in a file's name. Most systems take 255


class Download(Shortcut):
    """Fetch a file from Google Drive. A Google document is exported, as docx, pdf or others."""

    def options(self, parser: ArgumentParser) -> None:
        """Say what to fetch, and where to."""
        parser.add_argument("file", help="the file's link or ID")
        parser.add_argument(
            "target", nargs="?", type=Path, default=Path(), help="a file or folder for it"
        )
        parser.add_argument("--as", dest="ending", metavar="FORMAT", help="docx, pdf, csv, md, ...")

    def run(self, client: Client, options: Namespace) -> object:
        """Fetch it, and say where it is."""
        return {"saved": str(download(client, options.file, options.target, options.ending))}


class Upload(Shortcut):
    """Put files into Google Drive."""

    def options(self, parser: ArgumentParser) -> None:
        """Say which files, and into which folder."""
        parser.add_argument("files", nargs="+", type=Path)
        parser.add_argument("--to", metavar="FOLDER", help="the link or ID of a folder there")

    def run(self, client: Client, options: Namespace) -> object:
        """Send them one after the other, and say of each what it is called there."""
        if missing := [str(path) for path in options.files if not path.is_file()]:
            raise WorkspaceError(f"nothing was sent, as there is no file {', '.join(missing)}")
        return (upload(client, path, options.to) for path in options.files)


def upload(client: Client, path: Path, folder: str | None = None) -> Any:
    """Put a file into Google Drive. Return its `id`, `name` and `webViewLink`."""
    body: dict[str, object] = {"name": path.name}
    if folder:
        body["parents"] = [file_id(folder)]
    return client.drive.files.create.upload(
        path, body, fields="id,name,webViewLink", supportsAllDrives=True
    )


def download(
    client: Client, file: str, target: Path | None = None, ending: str | None = None
) -> Path:
    """Fetch a file from Google Drive, and return its path. A file that is there is not replaced.

    The target is a file or a folder that exists. The ending, such as "pdf", is the format in which
    a Google document is wanted.
    """
    about = _about(client, file_id(file))
    kind, name = about["mimeType"], about["name"]
    method, parameters = client.drive.files.get, {"supportsAllDrives": True}
    if kind.startswith(GOOGLES):
        ending, media_type = _format(client, about, ending)
        method, parameters = client.drive.files.export, {"mimeType": media_type}
        name = f"{name}.{ending}"
    elif ending:
        raise WrongCall(f"{name} is no Google document, so it only comes as it is")
    path = target or Path()
    if path.is_dir():
        path /= _file_name(name)
    if path.exists():
        raise WorkspaceError(f"{path} is there already. Say another name, or move it away")
    return method.download(path, fileId=about["id"], **parameters)


def _file_name(name: str) -> str:
    """A name that every system takes. Drive allows any sign in it, and any length."""
    name = FORBIDDEN.sub("_", name).strip(". ") or "file"
    dot = name.rfind(".", -10)
    stem, ending = (name[:dot], name[dot:]) if dot > 0 else (name, "")
    return stem.encode()[: LONGEST - len(ending.encode())].decode(errors="ignore") + ending


def file_id(link: str) -> str:
    """The ID in a link to a file or a folder. An ID is returned as it is."""
    parts = urlsplit(link)
    if not parts.scheme:
        return file_id(f"https://{link}") if "/" in link else link
    found = re.findall(r"/(?:d|folders)/([\w-]+)", parts.path) + parse_qs(parts.query).get("id", [])
    if not found:
        raise WrongCall(f"there is no file ID in {link}")
    return found[0]


def _about(client: Client, identity: str) -> dict[str, Any]:
    """What the file is. Behind one of Drive's own shortcuts, it is the file that this leads to."""
    fields = "id,name,mimeType,shortcutDetails(targetId)"
    about = client.drive.files.get(fileId=identity, fields=fields, supportsAllDrives=True)
    if "shortcutDetails" in about:
        return _about(client, about["shortcutDetails"]["targetId"])
    return about


def _format(client: Client, about: dict[str, Any], ending: str | None) -> tuple[str, str]:
    """The format for a Google document that is wanted, or else the first that Google offers."""
    exports = client.drive.about.get(fields="exportFormats")["exportFormats"]
    offered = [one for one in FORMATS if FORMATS[one] in exports.get(about["mimeType"], ())]
    if not offered:
        kind = about["mimeType"].removeprefix(GOOGLES)
        raise WorkspaceError(f"{about['name']} is a {kind}, which Google does not export")
    if ending is None:
        ending = next((one for one in FIRST if one in offered), offered[0])
    if ending not in offered:
        raise WrongCall(f"{about['name']} comes as {', '.join(offered)}, but not as {ending}")
    return ending, FORMATS[ending]
