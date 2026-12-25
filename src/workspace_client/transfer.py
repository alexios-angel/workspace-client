"""Files on their way to Google and back, for lines that break."""

from __future__ import annotations

import json
import logging
import shutil
import tempfile
import time
import uuid
from collections.abc import Generator
from contextlib import contextmanager
from dataclasses import dataclass, replace
from pathlib import Path
from typing import IO

import requests

from workspace_client.call import Call
from workspace_client.errors import ConnectionLost, WorkspaceError
from workspace_client.media import UNKNOWN, type_of
from workspace_client.transport import Transport

IN_ONE = 5 * 1024 * 1024  # up to this size, Google advises to send a file in one request
PIECE = 16 * 1024 * 1024  # a multiple of 256 KiB, as Google wants it
READ = 1024 * 1024  # a download is written in parts of this size
TRIES = 5  # without any progress

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class Content:
    """What is uploaded: a file or bytes, with its media type."""

    source: Path | bytes
    media_type: str
    size: int

    @classmethod
    def of(cls, source: str | Path | bytes, media_type: str | None = None) -> Content:
        """Look at the file, or the bytes."""
        if isinstance(source, bytes):
            return cls(source, media_type or UNKNOWN, len(source))
        path = Path(source)
        if not path.is_file():
            raise WorkspaceError(f"there is no file {path}")
        return cls(path, media_type or type_of(path), path.stat().st_size)

    def read(self, start: int, most: int) -> bytes:
        """A part of it."""
        if isinstance(self.source, bytes):
            return self.source[start : start + most]
        try:
            with self.source.open("rb") as file:
                file.seek(start)
                part = file.read(most)
        except OSError as error:
            raise WorkspaceError(f"{self.source} cannot be read: {error.strerror}") from error
        if len(part) < min(most, self.size - start):
            raise WorkspaceError(f"{self.source} became shorter while it was sent")
        return part


def upload(
    transport: Transport, call: Call, content: Content, can_resume: bool
) -> requests.Response:
    """Send a call with its content, the way that Google advises for the size."""
    if can_resume and content.size > IN_ONE:
        return _in_pieces(transport, call, content)
    edge = uuid.uuid4().hex
    parts = (
        ("application/json; charset=UTF-8", json.dumps(call.body or {}).encode()),
        (content.media_type, content.read(0, content.size)),
    )
    data = b"".join(
        f"--{edge}\r\nContent-Type: {kind}\r\n\r\n".encode() + part + b"\r\n"
        for kind, part in parts
    )
    return transport.send(
        replace(
            _with_type(call, "multipart"),
            body=None,
            content=data + f"--{edge}--\r\n".encode(),
            headers={"Content-Type": f"multipart/related; boundary={edge}"},
        )
    )


def _in_pieces(transport: Transport, call: Call, content: Content) -> requests.Response:
    """Send the content piece by piece. After a loss, Google says where to go on."""
    about = {
        "X-Upload-Content-Type": content.media_type,
        "X-Upload-Content-Length": str(content.size),
    }
    begin = replace(_with_type(call, "resumable"), headers=about, is_repeatable=True)
    session = transport.send(begin).headers["Location"]
    sent = losses = 0
    while True:
        part = content.read(sent, PIECE)
        span = f"bytes {sent}-{sent + len(part) - 1}/{content.size}"
        try:
            answer = transport.send(_put(call, session, span, part))
        except WorkspaceError as error:
            losses += 1
            if not error.is_passing or losses == TRIES:
                raise
            log.info("%s. Asking where to go on", error)
            time.sleep(2**losses)
            answer = transport.send(_put(call, session, f"bytes */{content.size}", b""))
        if answer.status_code != 308:
            return answer
        arrived = _arrived(answer)
        losses = 0 if arrived > sent else losses
        sent = arrived
        log.info("%s: sent %.0f%%", call.name, 100 * sent / content.size)


def _with_type(call: Call, upload_type: str) -> Call:
    return replace(call, url=f"{call.url}{'&' if '?' in call.url else '?'}uploadType={upload_type}")


def _put(call: Call, session: str, span: str, part: bytes) -> Call:
    """A piece for an upload that has begun, or, without one, the question what has arrived."""
    return Call(
        call.name,
        "PUT",
        session,
        content=part,
        headers={"Content-Range": span},
        scopes=call.scopes,
        is_repeatable=not part,
    )


def _arrived(answer: requests.Response) -> int:
    """How many bytes Google has: with "bytes=0-42" it is 43, and without the header none."""
    last = answer.headers.get("Range", "").rpartition("-")[2]
    return int(last) + 1 if last else 0


def download(transport: Transport, call: Call, target: Path) -> Path:
    """Fetch the content that a call asks for into a file. After a loss, go on where it broke."""
    try:
        return _download(transport, call, target)
    except OSError as error:
        raise WorkspaceError(f"{target} cannot be written: {error.strerror or error}") from error


def _download(transport: Transport, call: Call, target: Path) -> Path:
    losses, version, changes = 0, {}, 0
    with _new(target) as file:
        while True:
            have = file.tell()
            headers = {"Accept-Encoding": "identity"}  # or else a part could not be asked for
            if have:
                headers["Range"] = f"bytes={have}-"
            answer = transport.send(replace(call, headers=headers), stream=True)
            if answer.status_code != 206:  # Google sends all of it, also when a part was asked for
                file.seek(0)
                file.truncate()
                version = _version(answer)
            elif _is_other(version, _version(answer)):
                changes += 1
                if changes == TRIES:
                    raise WorkspaceError(f"{call.name}: the file changes faster than it arrives")
                log.info("%s: the file has changed at Google. Beginning again", call.name)
                file.seek(0)
                file.truncate()
                continue
            try:
                for part in answer.iter_content(READ):
                    file.write(part)
            except requests.RequestException as error:
                losses = 0 if file.tell() > have else losses + 1
                if losses == TRIES:
                    raise ConnectionLost(f"{call.name}: the file broke off: {error}") from error
                log.info("%s: the file broke off. Going on", call.name)
                time.sleep(2**losses)
            else:
                return target


def _version(answer: requests.Response) -> dict[str, str]:
    """What tells one version of a file from the next, as far as Google says it."""
    total = answer.headers.get("Content-Range", "").rpartition("/")[2]
    said = {"size": total or answer.headers.get("Content-Length", "")}
    return said | {name: answer.headers.get(name, "") for name in ("ETag", "X-Goog-Hash")}


def _is_other(one: dict[str, str], two: dict[str, str]) -> bool:
    """Whether two answers are of different versions. What only one of them says does not count."""
    return any(one[name] and two[name] and one[name] != two[name] for name in one)


@contextmanager
def _new(target: Path) -> Generator[IO[bytes]]:
    """A new file that takes the target's place, and its permissions, when all went well."""
    target.parent.mkdir(parents=True, exist_ok=True)
    if target.is_dir():
        raise WorkspaceError(f"{target} is a folder. Give the file in it a name")
    with tempfile.TemporaryDirectory(dir=target.parent, prefix=".workspace-client-") as folder:
        new = Path(folder, "new")
        with new.open("wb") as file:
            yield file
        if target.exists():
            shutil.copymode(target, new)
        new.replace(target)
