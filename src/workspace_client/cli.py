"""The command: `workspace-client drive files list --pageSize 5`.

The words lead to a method. Its options come from Google's description, so they are only known when
the words have been read.
"""

from __future__ import annotations

import argparse
import io
import itertools
import json
import logging
import os
import shutil
import sys
import tempfile
import textwrap
from collections.abc import Callable, Iterator, Sequence
from importlib.metadata import version
from pathlib import Path
from typing import Any

from workspace_client import shortcuts, sign_in, words
from workspace_client.client import Client
from workspace_client.description import Place
from workspace_client.errors import DryRun, WorkspaceError, WrongCall
from workspace_client.resources import Method, place_of

NAME = "workspace-client"
OVERVIEW = f"""\
examples:
  {NAME} drive files list --pageSize 5 --fields 'files(id,name)'
  {NAME} drive files list --help    what a method takes and returns
  {NAME} drive files                the methods of a resource
  {NAME} drive File                 the fields of one of the API's types
  {NAME} apis calendar              the APIs of Google with this word
  {NAME} sign-in                    the ways to sign in

shortcuts, for common jobs:
"""


def main(arguments: Sequence[str] | None = None) -> int:
    """Run the command, and return its exit code."""
    logging.basicConfig(level=logging.WARNING, format=f"{NAME}: %(message)s", force=True)
    logging.getLogger("workspace_client").setLevel(logging.INFO)
    logging.getLogger("google.auth").setLevel(logging.ERROR)  # it warns of a project we never use
    if isinstance(sys.stdout, io.TextIOWrapper) and not sys.stdout.isatty():
        sys.stdout.reconfigure(encoding="utf-8")  # Windows has other ideas for files and pipes
    try:
        try:
            _run(list(sys.argv[1:] if arguments is None else arguments))
        finally:  # also after --help, which ends with a SystemExit
            sys.stdout.flush()
    except BrokenPipeError:  # whoever read our output has enough, as in `| head`
        os.dup2(os.open(os.devnull, os.O_WRONLY), 1)
        return 1
    except DryRun as stopped:
        _show(stopped.call.as_dict())
    except WorkspaceError as error:
        print(f"{NAME}: {error}", file=sys.stderr)
        return 2 if isinstance(error, WrongCall) else 1
    except OSError as error:
        print(f"{NAME}: {error}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        return 130
    return 0


def _run(arguments: list[str]) -> None:
    if odd := [one for one in arguments if any("\ud800" <= sign <= "\udfff" for sign in one)]:
        raise WrongCall(f"this is no text in UTF-8: {odd[0]!a}")
    first, rest = (arguments or [""])[0], arguments[1:]
    if first.startswith("+"):
        _shortcut(first[1:], rest)
    elif first in COMMANDS:
        COMMANDS[first](rest)
    elif first and not first.startswith("-"):
        _google(arguments)
    else:
        _overview().parse_args(arguments or ["--help"])


def _overview() -> argparse.ArgumentParser:
    rows = [(f"+{name}", _about_shortcut(name)) for name in shortcuts.names()]
    parser = _parser(
        "", "Call any method of any Google Workspace API.", OVERVIEW + words.table(rows)
    )
    parser.usage = f"{NAME} API [RESOURCE ...] METHOD [options]\n       {NAME} +SHORTCUT [options]"
    parser.add_argument("--version", action="version", version=f"{NAME} {version(NAME)}")
    return parser


def _about_shortcut(name: str) -> str:
    try:
        return _first_line(shortcuts.load(name))
    except WorkspaceError as error:
        return f"broken: {error}"


def _apis(arguments: list[str]) -> None:
    parser = _parser("apis", "List the APIs that Google has.")
    parser.add_argument("words", nargs="*", help="only those with all of these words")
    _add_json(parser)
    options = parser.parse_args(arguments)
    found = [
        api
        for api in Client().apis()
        if all(word.lower() in f"{api['name']} {api['title']}".lower() for word in options.words)
    ]
    if options.json:
        _show(found)
        return
    names = [f"{one['name']}{'' if one['preferred'] else ':' + one['version']}" for one in found]
    print(words.table(zip(names, (one["title"] for one in found), strict=True)))


def _sign_in(arguments: list[str]) -> None:
    parser = _parser("sign-in", "Show the ways to sign in, in the order in which they are tried.")
    _add_json(parser)
    options = parser.parse_args(arguments)
    rows = [{"name": name, **_state(name)} for name in sign_in.names()]
    if options.json:
        _show(rows)
        return
    for row in rows:
        print(f"{row['name']}: {row['state']}")
        print(textwrap.indent(words.wrapped(row["about"]), "    "))


def _state(name: str) -> dict[str, str]:
    """Whether a way to sign in is set up here, and what is written about it."""
    try:
        way = sign_in.load(name)
    except WorkspaceError as error:
        return {"state": "broken", "about": str(error)}
    try:
        state = "set up" if sign_in.ask(name) else "not set up"
    except WorkspaceError as error:
        state = f"does not work: {error}"
    return {"state": state, "about": sign_in.advice(way)}


COMMANDS: dict[str, Callable[[list[str]], None]] = {"apis": _apis, "sign-in": _sign_in}


def _shortcut(name: str, arguments: list[str]) -> None:
    shortcut = shortcuts.load(name)
    parser = _parser(f"+{name}", _first_line(shortcut))
    shortcut.options(parser)
    _add_common(parser)
    options = parser.parse_args(arguments)
    client = Client(sign_in=options.sign_in, dry_run=options.dry_run)
    _show(shortcut.run(client, options))


def _google(arguments: list[str]) -> None:
    """Follow the words to a method and call it, or show what is where they lead."""
    path = list(itertools.takewhile(lambda one: not one.startswith("-"), arguments))
    rest, api = arguments[len(path) :], place_of(Client().api(path[0])).api
    if len(path) == 2 and path[1] in api.get("schemas", {}):
        _parser(" ".join(path), "Show the fields of a type.").parse_args(rest)
        print(words.type_of(api, path[1]))
        return
    place = place_of(_follow(Client(), path))
    if not place.method:
        parser = _parser(" ".join(path), "Show the names that can follow.")
        _add_json(parser)
        _show(place.names if parser.parse_args(rest).json else words.about(place))
        return
    options = vars(_method_parser(place, " ".join(path)).parse_args(rest))
    client = Client(sign_in=options["sign_in"], dry_run=options["dry_run"])
    _call(_follow(client, path), place, options)


def _follow(client: Client, path: Sequence[str]) -> Any:
    at = client.api(path[0])
    for name in path[1:]:
        at = at[name]
    return at


def _call(method: Method, place: Place, options: dict[str, Any]) -> None:
    """Call a method the way that the options say."""
    parameters = {name: options[name] for name in (*place.parameters, "fields")}
    body = _json(options["body"]) if options.get("body") is not None else None
    if options.get("upload") is not None:
        _show(method.upload(options["upload"], body, **parameters))
    elif options.get("output") is not None:
        _show(_download(method, options["output"], parameters))
    elif options.get("all_pages"):
        _show(method.pages(body, **parameters))
    else:
        _show(method(body, **parameters))


def _method_parser(place: Place, path: str) -> argparse.ArgumentParser:
    """The options of a method: Google's parameters under Google's names, and ours."""
    method = place.method
    epilog = "\n\n".join(words.json_and_scopes(place))
    parser = _parser(path, method.get("description", ""), epilog)
    for name in words.in_order(place.parameters):
        _add_parameter(parser, name, place.parameters[name])
    parser.add_argument("--fields", help="only these parts of the answer, as in 'files(id,name)'")
    if "request" in method:
        parser.add_argument(
            "--body", metavar="JSON", help="what to send; @FILE reads a file, - standard input"
        )
    if "mediaUpload" in method:
        parser.add_argument("--upload", metavar="FILE", help="a file to send with it")
    if method.get("supportsMediaDownload"):
        parser.add_argument("--output", metavar="FILE", help="fetch the content; - prints it")
    if place.next_token:
        parser.add_argument("--all-pages", action="store_true", help="every page, one on each line")
    _add_common(parser)
    return parser


def _add_parameter(parser: argparse.ArgumentParser, name: str, one: dict[str, Any]) -> None:
    """Make a parameter of Google's an option."""
    more: dict[str, Any] = {}
    if one.get("repeated"):
        more["action"] = "append"
    elif one.get("type") == "boolean":
        more |= {"nargs": "?", "const": "true"}
    parser.add_argument(
        f"--{name}",
        dest=name,
        required=one.get("required", False),
        metavar=one.get("type", "string").upper(),
        help=words.parameter(one).replace("%", "%%"),
        **more,
    )


def _add_common(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--sign-in", metavar="WAY", help=f"sign in this way only: {NAME} sign-in")
    parser.add_argument(
        "--dry-run", action="store_true", help="show the first call, and send nothing"
    )


def _add_json(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--json", action="store_true", help="for programs")


def _parser(path: str, description: str, epilog: str = "") -> argparse.ArgumentParser:
    return argparse.ArgumentParser(
        prog=f"{NAME} {path}".strip(),
        description=words.wrapped(description).replace("%", "%%"),
        epilog=epilog.replace("%", "%%"),
        formatter_class=argparse.RawDescriptionHelpFormatter,
        allow_abbrev=False,
    )


def _json(text: str) -> Any:
    """The JSON given on the command line, in a file, or on standard input."""
    try:
        if text == "-":
            text = sys.stdin.read()
        elif text.startswith("@"):
            text = Path(text[1:]).read_text("utf-8")
        return json.loads(text, parse_constant=_no_constant)
    except (OSError, ValueError) as error:
        raise WrongCall(f"--body has to be JSON, or @FILE with JSON in it: {error}") from None


def _no_constant(name: str) -> None:
    raise ValueError(f"{name} is not a value in JSON")


def _download(method: Method, target: str, parameters: dict[str, Any]) -> object:
    if target != "-":
        return {"saved": str(method.download(target, **parameters))}
    with tempfile.TemporaryDirectory(prefix=NAME) as folder:
        arrived = method.download(Path(folder, "content"), **parameters)
        with arrived.open("rb") as file:
            shutil.copyfileobj(file, sys.stdout.buffer)
    return None


def _show(answer: object) -> None:
    """Print an answer: text and bytes as they are, all else as JSON, and None not at all.

    What comes one by one is printed as it comes, each on its own line.
    """
    if isinstance(answer, bytes):
        sys.stdout.buffer.write(answer)
    elif isinstance(answer, str):
        print(answer)
    elif isinstance(answer, Iterator):
        for one in answer:
            print(json.dumps(one, ensure_ascii=False), flush=True)
    elif answer is not None:
        print(json.dumps(answer, indent=2, ensure_ascii=False))


def _first_line(shortcut: shortcuts.Shortcut) -> str:
    return (type(shortcut).__doc__ or "").strip().partition("\n")[0]
