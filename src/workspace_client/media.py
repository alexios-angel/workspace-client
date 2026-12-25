"""Media types, the same on every system.

Python's own table lacks some of these, and adds what the system says, which differs.
"""

from __future__ import annotations

import mimetypes
from pathlib import Path

UNKNOWN = "application/octet-stream"
OFFICE = "application/vnd.openxmlformats-officedocument"
OPEN = "application/vnd.oasis.opendocument"
FORMATS = {
    "docx": f"{OFFICE}.wordprocessingml.document",
    "xlsx": f"{OFFICE}.spreadsheetml.sheet",
    "pptx": f"{OFFICE}.presentationml.presentation",
    "odt": f"{OPEN}.text",
    "ods": f"{OPEN}.spreadsheet",
    "odp": f"{OPEN}.presentation",
    "pdf": "application/pdf",
    "txt": "text/plain",
    "md": "text/markdown",
    "rtf": "application/rtf",
    "html": "text/html",
    "epub": "application/epub+zip",
    "csv": "text/csv",
    "tsv": "text/tab-separated-values",
    "svg": "image/svg+xml",
    "png": "image/png",
    "jpg": "image/jpeg",
    "zip": "application/zip",
    "json": "application/vnd.google-apps.script+json",
}

_TABLE = mimetypes.MimeTypes()
for _ending, _type in FORMATS.items():
    if _ending != "json":  # a script of Google's is exported as JSON of its own kind
        _TABLE.add_type(_type, f".{_ending}")


def type_of(path: Path) -> str:
    """The media type that fits a file's name."""
    kind, packed = _TABLE.guess_type(path.name)
    if packed:  # as in table.csv.gz
        return "application/gzip" if packed == "gzip" else UNKNOWN
    return kind or UNKNOWN
