"""Google's descriptions as text for people: what a listing, `--help` and Python's shell show."""

from __future__ import annotations

import textwrap
from collections.abc import Iterable, Mapping
from typing import Any

from workspace_client.description import Place

WIDTH = 100
FOR_GOOGLE = "Output only"  # how the description of what only Google can set begins


def about(place: Place) -> str:
    """What is at a place: a method in full, or the names that can follow."""
    if not place.method:
        return f"{place.name}\n{_names(place)}"
    parts = [place.name, wrapped(place.method.get("description"))]
    if place.parameters:
        rows = [(name, parameter(place.parameters[name])) for name in in_order(place.parameters)]
        parts.append(f"Parameters:\n{table(rows)}")
    return "\n\n".join([*parts, *json_and_scopes(place)])


def json_and_scopes(place: Place) -> list[str]:
    """What a method takes and returns as JSON, and what a sign-in has to cover."""
    parts, method = [], place.method
    if "request" in method:
        parts.append(f"The body, as JSON: {_side(place, 'request')}")
    if "response" in method:
        parts.append(f"The answer: {_side(place, 'response')}")
    if scopes := method.get("scopes"):
        parts.append("\n  ".join(["Scopes, of which one is enough:", *scopes]))
    return parts


def _side(place: Place, side: str) -> str:
    """What goes one way. A few methods take or give any JSON object, which has no type name."""
    name = place.method[side].get("$ref")
    return type_of(place.api, name, is_sent=side == "request") if name else "any object"


def type_of(api: Mapping[str, Any], name: str, *, is_sent: bool = False) -> str:
    """The fields of one of the API's types. Of one that is sent, only those that can be set."""
    rows = [
        (field, f"{_kind(one)}. {flat(one.get('description'))}")
        for field, one in api["schemas"][name].get("properties", {}).items()
        if not (is_sent and one.get("description", "").startswith(FOR_GOOGLE))
    ]
    return f"{name}\n{table(rows)}"


def parameter(one: Mapping[str, Any]) -> str:
    """What Google says about a parameter, on one line."""
    needed = "Needed. " if one.get("required") else ""
    choices = f" One of: {', '.join(one['enum'])}" if one.get("enum") else ""
    return f"{needed}{_kind(one)}. {flat(one.get('description'))}{choices}"


def in_order(parameters: Mapping[str, Any]) -> list[str]:
    """The names of the parameters: first those that have to be given."""
    return sorted(parameters, key=lambda name: (not parameters[name].get("required"), name))


def table(rows: Iterable[tuple[str, str]]) -> str:
    """Names with what is said about each, a row for each, cut to the width of a page."""
    rows = list(rows)
    wide = max((len(name) for name, _ in rows), default=0) + 4
    room = max(WIDTH - wide, 20)
    return "\n".join(
        f"  {name}".ljust(wide) + textwrap.shorten(said, room, placeholder=" ...")
        for name, said in rows
    )


def flat(text: str | None) -> str:
    """A text on one line."""
    return " ".join((text or "").split())


def wrapped(text: str | None) -> str:
    """A text in lines of a page's width. Links stay whole."""
    return textwrap.fill(flat(text), WIDTH, break_long_words=False, break_on_hyphens=False)


def _names(place: Place) -> str:
    rows = [(name, ", ".join(place.step(name).names)) for name in sorted(place.resources)]
    rows += [(name, flat(one.get("description"))) for name, one in sorted(place.methods.items())]
    return table(rows)


def _kind(one: Mapping[str, Any]) -> str:
    """The type of a field or a parameter in a word or two: "string", "list of User"."""
    if one.get("type") == "array" or one.get("repeated"):
        return f"list of {_kind(one.get('items') or {'type': one.get('type')})}"
    if "additionalProperties" in one:
        return f"names with {_kind(one['additionalProperties'])}"
    return one.get("$ref") or one.get("type") or "anything"
