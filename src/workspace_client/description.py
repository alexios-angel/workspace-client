"""Reading Google's description of an API: what is where, and what a call has to look like.

Nothing is sent from here, and nothing here knows any of Google's services.
"""

from __future__ import annotations

import difflib
import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import quote, urlencode

from workspace_client.call import Call
from workspace_client.errors import WrongCall

REPEATABLE = {"GET", "PUT"}  # doing one of these twice is the same as doing it once
NEXT = ("nextPageToken", "pageToken")
GAP = re.compile(r"\{(\+?)(\w+)\}")  # where a parameter goes in an address


@dataclass(frozen=True)
class Place:
    """One place in the description: the API as a whole, a resource in it, or a method.

    `node` holds the resources and methods inside it. `method` is empty when it is no method.
    """

    api: Mapping[str, Any]
    name: str
    node: Mapping[str, Any]
    method: Mapping[str, Any] = field(default_factory=dict)

    @property
    def resources(self) -> Mapping[str, Any]:
        """The resources inside it."""
        return self.node.get("resources", {})

    @property
    def methods(self) -> Mapping[str, Any]:
        """The methods inside it."""
        return self.node.get("methods", {})

    @property
    def names(self) -> list[str]:
        """The names of both."""
        return sorted({*self.resources, *self.methods})

    @property
    def parameters(self) -> Mapping[str, Any]:
        """What the method takes by name, without what every method of the API takes."""
        return self.method.get("parameters", {})

    def fields(self, side: str) -> Mapping[str, Any]:
        """What the JSON that goes one way, the "request" or the "response", can hold."""
        name = self.method.get(side, {}).get("$ref")
        return self.api.get("schemas", {}).get(name, {}).get("properties", {})

    @property
    def next_token(self) -> str | None:
        """What an answer calls the token for the page after it. None: there is only one page."""
        if not ("pageToken" in self.parameters or "pageToken" in self.fields("request")):
            return None
        return next((name for name in NEXT if name in self.fields("response")), None)

    def step(self, name: str) -> Place:
        """The place with this name inside it. A few names stand for a resource and a method."""
        if not self.names:
            raise WrongCall(f"{self.name} is a method: there is no {name} in it")
        name = name if name in self.names else name.removesuffix("_")
        if name not in self.names:
            raise WrongCall(f"{self.name} has no {name}{instead(name, self.names)}")
        path, method = f"{self.name}.{name}", self.methods.get(name, {})
        return Place(self.api, path, self.resources.get(name, {}), method)

    def call(self, body: Any, parameters: Mapping[str, Any], *, is_upload: bool = False) -> Call:
        """The call that these make, checked against the description."""
        given = self._checked(parameters)
        if body is not None and "request" not in self.method:
            raise WrongCall(f"{self.name} takes no body")
        in_path = {name for _, name in GAP.findall(self.method["path"])}
        query = [(name, one) for name in given if name not in in_path for one in given[name]]
        method = self.method["httpMethod"]
        return Call(
            self.name,
            method,
            self._address(given, is_upload) + ("?" + urlencode(query) if query else ""),
            body=body,
            # For what everybody may see, a key is enough
            scopes=() if "key" in given else tuple(self.method.get("scopes", ())),
            is_repeatable=method in REPEATABLE,
        )

    def _checked(self, parameters: Mapping[str, Any]) -> dict[str, list[str]]:
        """The parameters as text, under Google's names. None means that one is not given."""
        known = {**self.api.get("parameters", {}), **self.parameters}
        given: dict[str, list[str]] = {}
        for name, value in parameters.items():
            if value is None:
                continue
            real = name if name in known else name.removesuffix("_")
            if real not in known:
                hint = instead(name, self.parameters)
                raise WrongCall(f"{self.name} has no parameter {name}{hint}")
            given[real] = _texts(value)
        missing = [
            name
            for name, one in self.parameters.items()
            if one.get("required") and name not in given
        ]
        if missing:
            raise WrongCall(f"{self.name} needs {', '.join(missing)}")
        return given

    def _address(self, given: Mapping[str, Sequence[str]], is_upload: bool) -> str:
        root, service = self.api["rootUrl"], self.api.get("servicePath", "")
        if is_upload:
            template = root.rstrip("/") + self.method["mediaUpload"]["protocols"]["simple"]["path"]
        elif given.get("alt") == ["media"] and self.method.get("useMediaDownloadService"):
            template = f"{root}download/{service}{self.method['path']}"
        else:
            template = f"{root}{service}{self.method['path']}"
        return GAP.sub(lambda gap: self._filled(gap[2], given[gap[2]], bool(gap[1])), template)

    def _filled(self, name: str, texts: Sequence[str], is_path: bool) -> str:
        """A parameter as a piece of the address, or as several pieces when it is a path."""
        value, pattern = "".join(texts), self.parameters[name].get("pattern")
        if pattern and not re.fullmatch(pattern, value):
            raise WrongCall(f"{self.name}: {name} has to look like {pattern}, not {value!r}")
        if {"", ".", ".."} & set(value.split("/") if is_path else [value]):
            raise WrongCall(f"{self.name}: {name} cannot be {value!r}")  # it is another address
        return quote(value, safe="/" if is_path else "")


def instead(name: str, known: Iterable[str]) -> str:
    """What to say after a name that does not exist."""
    names = sorted(known)
    if close := difflib.get_close_matches(name, names, n=3):
        return f". Did you mean {' or '.join(close)}?"
    return f". It has: {', '.join(names) or 'none'}"


def _texts(value: object) -> list[str]:
    """A value as text for an address. A list is a parameter that is given more than once."""
    if isinstance(value, list | tuple):
        return [text for one in value for text in _texts(one)]
    return [str(value).lower() if isinstance(value, bool) else str(value)]
