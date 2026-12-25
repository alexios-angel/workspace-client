"""What Python programs work with: `client.drive.files.list(pageSize=5)`.

All public attributes of a resource are Google's names. So what else there is to know about one is
behind the function `place_of`, and not in an attribute.
"""

from __future__ import annotations

from collections.abc import Iterator, Mapping
from pathlib import Path
from typing import Any

from workspace_client import transfer, words
from workspace_client.description import Place
from workspace_client.errors import WrongCall
from workspace_client.transport import Transport


class Resource:
    """An API, or a part of one. Its attributes are its methods and the resources inside it."""

    def __init__(self, transport: Transport, place: Place) -> None:
        """Stand for one place in the description of an API."""
        self._transport = transport
        self._place = place

    def __getitem__(self, name: str) -> Any:
        """The method or the resource with this name, also when it is no name in Python."""
        place = self._place.step(name)
        return (Method if place.method else Resource)(self._transport, place)

    def __getattr__(self, name: str) -> Any:
        """The method or the resource with this name. A name like `import` is written `import_`."""
        if name.startswith("_"):  # notebooks and copy() look for names like these
            raise AttributeError(name)
        try:
            return self[name]
        except WrongCall as error:
            raise AttributeError(str(error)) from None

    def __dir__(self) -> list[str]:
        """The names that can follow, so that a shell can complete them."""
        return sorted({*super().__dir__(), *self._place.names})

    def __repr__(self) -> str:
        """What Google says about it."""
        return words.about(self._place)


class Method(Resource):
    """One method of an API. Call it with its parameters by name."""

    def __call__(self, body: Any = None, /, **parameters: Any) -> Any:
        """Send the call, and return Google's answer.

        The body comes first, for a method that takes one. The answer is what the JSON holds, None
        when there is none, or bytes when it is something else, such as a file's content.
        """
        answer = self._transport.send(self._place.call(body, parameters))
        if parameters.get("alt") == "media":
            return answer.content
        is_json = answer.headers.get("Content-Type", "").startswith("application/json")
        if is_json and "response" in self._place.method:
            return answer.json()
        return answer.content or None

    def pages(self, body: Any = None, /, **parameters: Any) -> Iterator[Any]:
        """Send the call, and again for each further page. Give the pages one after the other."""
        named = self._place.next_token
        if named is None:
            raise WrongCall(f"{self._place.name} gives one answer, and no pages")
        if (fields := parameters.get("fields")) and fields != "*" and named not in fields:
            parameters["fields"] = f"{named},{fields}"  # without it, the first page looks like all
        while True:
            page = self(body, **parameters)
            yield page
            token = page.get(named)
            if not token:
                return
            if "pageToken" in self._place.parameters:
                parameters["pageToken"] = token
            else:
                body = {**(body if isinstance(body, Mapping) else {}), "pageToken": token}

    def upload(
        self,
        source: str | Path | bytes,
        body: Any = None,
        /,
        *,
        media_type: str | None = None,
        **parameters: Any,
    ) -> Any:
        """Send the call together with a file, or with bytes, and return Google's answer.

        Without a media type, the one that fits the file's name is used.
        """
        media = self._place.method.get("mediaUpload")
        if not media:
            raise WrongCall(f"{self._place.name} takes no file")
        content = transfer.Content.of(source, media_type)
        call = self._place.call(body, parameters, is_upload=True)
        can_resume = "resumable" in media["protocols"]
        return transfer.upload(self._transport, call, content, can_resume).json()

    def download(self, target: str | Path, /, **parameters: Any) -> Path:
        """Fetch the content that the method stands for into a file, and return its path.

        A file that is there already is replaced once the new one has arrived whole.
        """
        if not self._place.method.get("supportsMediaDownload"):
            raise WrongCall(f"{self._place.name} has no file to fetch")
        call = self._place.call(None, {**parameters, "alt": "media"})
        return transfer.download(self._transport, call, Path(target))


def place_of(resource: Resource) -> Place:
    """Where a resource or a method is in Google's description, with all that is said there."""
    return resource._place
