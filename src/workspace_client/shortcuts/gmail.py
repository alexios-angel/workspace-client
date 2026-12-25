"""Sending an email, which Gmail takes as a file in the format of mail programs."""

from __future__ import annotations

import email.errors
import email.policy
import sys
from argparse import ArgumentParser, Namespace
from collections.abc import Sequence
from email.message import EmailMessage
from pathlib import Path
from typing import TYPE_CHECKING, Any

from workspace_client.errors import WorkspaceError, WrongCall
from workspace_client.media import UNKNOWN, type_of
from workspace_client.shortcuts import Shortcut

if TYPE_CHECKING:
    from workspace_client.client import Client


class Send(Shortcut):
    """Send an email from your Gmail address, or keep it there as a draft."""

    def options(self, parser: ArgumentParser) -> None:
        """Say who gets what."""
        for name, who in (("--to", "who gets it"), ("--cc", "a copy"), ("--bcc", "a hidden copy")):
            parser.add_argument(
                name, action="append", default=[], metavar="ADDRESS", help=f"{who}, repeatable"
            )
        parser.add_argument("--subject", required=True)
        text = parser.add_mutually_exclusive_group(required=True)
        text.add_argument("--text", help="what it says")
        text.add_argument(
            "--text-file", type=Path, metavar="FILE", help="what it says; - reads standard input"
        )
        parser.add_argument("--html", type=Path, metavar="FILE", help="the same as a web page")
        parser.add_argument(
            "--attach", type=Path, action="append", default=[], metavar="FILE", help="repeatable"
        )
        parser.add_argument("--draft", action="store_true", help="do not send it yet")

    def run(self, client: Client, options: Namespace) -> object:
        """Put the email together, and hand it to Gmail."""
        message = compose(
            options.subject,
            options.text if options.text is not None else _text_in(options.text_file),
            to=options.to,
            cc=options.cc,
            bcc=options.bcc,
            html=_text_in(options.html) if options.html else None,
            attach=options.attach,
        )
        return send(client, message, draft=options.draft)


def compose(
    subject: str,
    text: str,
    *,
    to: Sequence[str] = (),
    cc: Sequence[str] = (),
    bcc: Sequence[str] = (),
    html: str | None = None,
    attach: Sequence[Path] = (),
) -> EmailMessage:
    """Put an email together."""
    message = EmailMessage()
    try:
        for name, who in (("To", to), ("Cc", cc), ("Bcc", bcc)):
            if who:
                message[name] = ", ".join(who)
                for one in message[name].addresses:
                    one.addr_spec.encode("ascii")  # what else there is, few servers take
        message["Subject"] = subject
    except ValueError as error:
        raise WrongCall(f"the email cannot be sent like this: {error}") from None
    message.set_content(text)
    if html is not None:
        message.add_alternative(html, subtype="html")
    for path in attach:
        found = type_of(path)
        if found.startswith("message/"):  # mail programs may not pack an email as we do a file
            found = UNKNOWN
        kind, _, part = found.partition("/")
        try:
            message.add_attachment(
                path.read_bytes(), maintype=kind, subtype=part, filename=path.name
            )
        except OSError as error:
            raise WorkspaceError(f"{path} cannot be read: {error.strerror}") from None
    return message


def send(client: Client, message: EmailMessage, *, draft: bool = False) -> Any:
    """Send an email, or keep it as a draft. Return what Gmail says about it."""
    if not (draft or message["To"] or message["Cc"] or message["Bcc"]):
        raise WrongCall("the email has nobody to go to")
    users = client.gmail.users
    method = users.drafts.create if draft else users.messages.send
    try:
        data = message.as_bytes(policy=email.policy.SMTP)
    except (email.errors.MessageError, ValueError) as error:
        raise WrongCall(f"the email cannot be sent like this: {error}") from None
    return method.upload(data, userId="me", media_type="message/rfc822")


def _text_in(file: Path) -> str:
    try:
        return sys.stdin.read() if str(file) == "-" else file.read_text("utf-8")
    except (OSError, UnicodeDecodeError) as error:
        raise WorkspaceError(f"{file} cannot be read: {error}") from None
