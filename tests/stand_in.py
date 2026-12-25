"""A stand-in for Google's servers, small enough to read. It sits where requests meets the network.

It has a Drive that keeps files, a Gmail that keeps emails, and the descriptions of a few APIs in
the format in which Google publishes them. `troubles` holds what goes wrong with the calls to come.
"""

import io
import itertools
import json
import re
from email import message_from_bytes, policy
from urllib.parse import parse_qs, unquote, urlsplit

import requests
import requests.adapters
import urllib3

DRIVE = "https://www.googleapis.com/auth/drive"
MAIL = "https://mail.google.com/"
DOCUMENT = "application/vnd.google-apps.document"
DOCX = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"


def text(about="", **more):
    return {"type": "string", "location": "query", "description": about, **more}


def in_path(about="", **more):
    return text(about, location="path", required=True, **more)


def method(verb, path, scopes=(DRIVE,), request=None, response=None, upload=None, **more):
    made = {"httpMethod": verb, "path": path, "description": f"What {path} does.", **more}
    if scopes:
        made["scopes"] = list(scopes)
    if request:
        made["request"] = {"$ref": request}
    if response:
        made["response"] = {"$ref": response}
    if upload:
        paths = {name: {"multipart": True, "path": f"/upload/{path}"} for name in upload}
        made |= {"supportsMediaUpload": True, "mediaUpload": {"protocols": paths}}
    return made


def schema(**fields):
    return {"type": "object", "properties": fields}


STRING, ONLY = {"type": "string"}, {"type": "string", "description": "Output only. Google's own."}
BOTH = ("simple", "resumable")
SHARED = {"fields": text(), "alt": text(), "key": text()}
FILE = {"fileId": in_path("The ID of the file."), "supportsAllDrives": {"type": "boolean"}}

APIS = {
    "drive": {
        "rootUrl": "https://www.googleapis.com/",
        "servicePath": "drive/v3/",
        "schemas": {
            "File": schema(
                id=STRING,
                name={"type": "string", "description": "The name of the file. 100% yours."},
                owners={"type": "array", "items": {"$ref": "User"}},
                webViewLink=ONLY,
            ),
            "FileList": schema(
                files={"type": "array", "items": {"$ref": "File"}}, nextPageToken=STRING
            ),
            "User": schema(displayName=STRING),
            "About": schema(kind=STRING),
        },
        "resources": {
            "about": {"methods": {"get": method("GET", "about", response="About")}},
            "files": {
                "methods": {
                    "list": method(
                        "GET",
                        "files",
                        response="FileList",
                        parameters={
                            "pageSize": {"type": "integer", "description": "How many, up to 100%."},
                            "pageToken": text(),
                            "q": text(),
                            "spaces": text(repeated=True),
                            "from": text(),
                        },
                    ),
                    "get": method(
                        "GET",
                        "files/{fileId}",
                        response="File",
                        parameters=FILE,
                        supportsMediaDownload=True,
                        useMediaDownloadService=True,
                    ),
                    "export": method(
                        "GET",
                        "files/{fileId}/export",
                        parameters={**FILE, "mimeType": text(required=True)},
                        supportsMediaDownload=True,
                        useMediaDownloadService=True,
                    ),
                    "create": method(
                        "POST",
                        "files",
                        request="File",
                        response="File",
                        parameters={"supportsAllDrives": {"type": "boolean"}},
                        supportsMediaUpload=True,
                        mediaUpload={
                            "protocols": {
                                name: {"multipart": True, "path": "/upload/drive/v3/files"}
                                for name in BOTH
                            }
                        },
                    ),
                    "delete": method("DELETE", "files/{fileId}", parameters=FILE),
                }
            },
        },
    },
    "gmail": {
        "rootUrl": "https://gmail.googleapis.com/",
        "schemas": {"Message": schema(id=ONLY), "Draft": schema(id=STRING)},
        "resources": {
            "users": {
                "resources": {
                    "messages": {
                        "methods": {
                            "send": method(
                                "POST",
                                "gmail/v1/users/{userId}/messages/send",
                                [MAIL],
                                "Message",
                                "Message",
                                BOTH,
                                parameters={"userId": in_path()},
                            ),
                            "import": method(
                                "POST",
                                "gmail/v1/users/{userId}/messages/import",
                                [MAIL],
                                "Message",
                                "Message",
                                parameters={"userId": in_path()},
                            ),
                        }
                    },
                    "drafts": {
                        "methods": {
                            "create": method(
                                "POST",
                                "gmail/v1/users/{userId}/drafts",
                                [MAIL],
                                "Draft",
                                "Draft",
                                BOTH,
                                parameters={"userId": in_path()},
                            )
                        }
                    },
                }
            }
        },
    },
    "sheets": {
        "rootUrl": "https://sheets.googleapis.com/",
        "schemas": {"ValueRange": schema(values={"type": "array", "items": {"type": "any"}})},
        "resources": {
            "spreadsheets": {
                "resources": {
                    "values": {
                        "methods": {
                            "get": method(
                                "GET",
                                "v4/spreadsheets/{spreadsheetId}/values/{range}",
                                response="ValueRange",
                                parameters={"spreadsheetId": in_path(), "range": in_path()},
                            )
                        }
                    }
                }
            }
        },
    },
    # Shapes that Google's other APIs have
    "zoo": {
        "rootUrl": "https://zoo.googleapis.com/",
        "schemas": {
            "Query": schema(pageToken=STRING),
            "Animals": schema(animals={"type": "array", "items": STRING}, nextPageToken=STRING),
            "Animal": schema(names={"type": "object", "additionalProperties": STRING}),
        },
        "methods": {"open": method("GET", "v1/open", (), response="Animal")},
        "resources": {
            "animals": {
                "methods": {
                    "query": method(
                        "POST", "v1/animals:query", request="Query", response="Animals"
                    ),
                    "get": method(
                        "GET",
                        "v1/{+name}",
                        response="Animal",
                        parameters={
                            "name": in_path(pattern="cages/[^/]+"),
                            "sort.by": text(enum=["age", "size"]),
                        },
                    ),
                    "tame": {
                        **method("POST", "v1/tame"),
                        "request": {"type": "object"},
                        "response": {"type": "object"},
                    },
                    "photo": method(
                        "POST", "v1/photo", request="Animal", response="Animal", upload=["simple"]
                    ),
                    "well-fed": method("GET", "v1/fed", response="Animal"),
                },
                "resources": {"query": {"methods": {"stop": method("POST", "v1/stop")}}},
            }
        },
    },
}
VERSIONS = {
    "drive": ("v2", "v3"),
    "gmail": ("v1",),
    "sheets": ("v4",),
    "zoo": ("v1",),
}


class Google(requests.adapters.BaseAdapter):
    """Google, as an adapter for a session of requests."""

    def __init__(self):
        super().__init__()
        self.asked = []  # every request that came
        self.troubles = []  # an answer from `trouble()`, "lost", "late" or ("cut", bytes)
        self.tokens = {"good": {DRIVE, MAIL}}
        self.files = {}
        self.emails = []
        self.drafts = []
        self.sessions = {}
        self._numbers = itertools.count(1)

    def close(self):
        pass

    def add(self, name, content=b"", kind="text/plain", **more):
        """Put a file into the Drive, and return its ID."""
        number = f"file{next(self._numbers)}"
        self.files[number] = {"id": number, "name": name, "mimeType": kind, "content": content}
        self.files[number] |= more
        return number

    @property
    def calls(self):
        """The verbs and paths of the calls to the APIs, without the descriptions."""
        parts = [(one.method, urlsplit(one.url)) for one in self.asked]
        return [
            f"{verb} {unquote(url.path)}"
            for verb, url in parts
            if "discovery" not in url.path and url.hostname != "oauth2.googleapis.com"
        ]

    def send(self, request, stream=False, timeout=None, verify=True, cert=None, proxies=None):
        self.asked.append(request)
        url = urlsplit(request.url)
        query = {name: values[-1] for name, values in parse_qs(url.query).items()}
        if "discovery" in url.path:
            return self._describe(request, url, query)
        if url.hostname == "oauth2.googleapis.com":
            return self._token(request)
        trouble = self.troubles.pop(0) if self.troubles else None
        if trouble == "lost":
            raise requests.ConnectionError("the line went dead")
        if isinstance(trouble, dict):
            return answer(request, **trouble)
        if refused := self._refusal(request, query):
            return answer(request, **refused)
        done = answer(request, **self._work(request, unquote(url.path), query))
        if trouble == "late":  # the work is done, and the answer is lost
            raise requests.ConnectionError("the line went dead")
        if trouble:
            return answer(request, done.status_code, done.content, done.headers, cut=trouble[1])
        return done

    def _describe(self, request, url, query):
        if url.path.endswith("/apis"):
            items = [
                {
                    "name": name,
                    "version": version,
                    "title": f"Google {name.capitalize()} API",
                    "preferred": version == versions[-1],
                    "discoveryRestUrl": f"https://{name}.googleapis.com/$discovery/rest"
                    f"?version={version}",
                }
                for name, versions in VERSIONS.items()
                for version in versions
            ]
            return answer(request, 200, {"items": items})
        name = url.hostname.partition(".")[0]
        return answer(request, 200, {"parameters": SHARED, **APIS[name], "name": name})

    def _token(self, request):
        fields = parse_qs(request.body if isinstance(request.body, str) else request.body.decode())
        if fields.get("refresh_token") == ["ended"]:
            return answer(request, 400, {"error": "invalid_grant", "error_description": "Ended."})
        return answer(request, 200, {"access_token": "good", "expires_in": 3600})

    def _refusal(self, request, query):
        """What is wrong with the sign-in, if anything is."""
        if query.get("key") == "public" or "/open" in request.url:
            return None
        scopes = self.tokens.get(request.headers.get("Authorization", "").removeprefix("Bearer "))
        if scopes is None:
            return trouble(401, "Invalid Credentials", "authError")
        needed = MAIL if "gmail" in request.url else DRIVE
        if needed not in scopes:
            return trouble(403, "Insufficient scopes.", "insufficientPermissions")
        return None

    def _work(self, request, path, query):
        if "Content-Range" in request.headers:
            return self._piece(request, path, query)
        if path.startswith("/upload/"):
            return self._upload(request, path.removeprefix("/upload"), query)
        for pattern, work in WORK.items():
            verb, _, place = pattern.partition(" ")
            if verb == request.method and (found := re.fullmatch(place, path)):
                return work(self, request, query, *found.groups())
        return trouble(404, "Not Found", "notFound")

    def _upload(self, request, path, query):
        if query["uploadType"] == "resumable":
            number = f"session{next(self._numbers)}"
            size = int(request.headers["X-Upload-Content-Length"])
            kind = request.headers["X-Upload-Content-Type"]
            about = json.loads(request.body or b"{}")
            self.sessions[number] = {"path": path, "about": about, "kind": kind, "size": size}
            self.sessions[number]["content"] = b""
            place = f"https://www.googleapis.com/upload{path}?uploadType=resumable&id={number}"
            return {"status": 200, "headers": {"Location": place}}
        head = f"Content-Type: {request.headers['Content-Type']}\r\n\r\n".encode()
        about, content = message_from_bytes(head + request.body, policy=policy.HTTP).iter_parts()
        kind = content.get_content_type()
        # The email package turns the lines of a text around, so the bytes are cut out by hand
        raw = request.body.split(b"\r\n\r\n", 2)[2].rpartition(b"\r\n--")[0]
        return self._keep(path, json.loads(about.get_content()), kind, raw)

    def _piece(self, request, path, query):
        session = self.sessions[query["id"]]
        span = matched(r"bytes (?:\*|(\d+)-(\d+))/(\d+)", request.headers["Content-Range"])
        content = request.body or b""
        if span[1]:
            assert int(span[1]) == len(session["content"]), "a piece that does not fit"
            assert int(span[2]) - int(span[1]) + 1 == len(content)
            session["content"] += content
        have = len(session["content"])
        if have == session["size"]:  # asked again, Google gives the same answer again
            if "done" not in session:
                parts = (session[name] for name in ("path", "about", "kind", "content"))
                session["done"] = self._keep(*parts)
            return session["done"]
        headers = {"Range": f"bytes=0-{have - 1}"} if have else {}
        return {"status": 308, "headers": headers}

    def _keep(self, path, about, kind, content):
        if "messages/send" in path or "drafts" in path:
            assert kind == "message/rfc822"
            (self.drafts if "drafts" in path else self.emails).append(content)
            return {"status": 200, "said": {"id": "mail1"}}
        if path == "/v1/photo":
            return {"status": 200, "said": {"size": len(content)}}
        number = self.add(about.get("name", "Untitled"), content, kind, about=about)
        return {"status": 200, "said": shown(self.files[number])}

    def _list(self, request, query):
        files = sorted(self.files.values(), key=lambda one: one["id"])
        start, size = int(query.get("pageToken", 0)), int(query.get("pageSize", 100))
        said = {"files": [shown(one) for one in files[start : start + size]]}
        fields = query.get("fields", "*")
        if start + size < len(files) and ("nextPageToken" in fields or fields == "*"):
            said["nextPageToken"] = str(start + size)
        return {"status": 200, "said": said}

    def _get(self, request, query, number):
        if number not in self.files:
            return trouble(404, f"File not found: {number}.", "notFound")
        file = self.files[number]
        if query.get("alt") != "media":
            return {"status": 200, "said": shown(file)}
        version = {"ETag": str(hash(file["content"]))}
        if part := request.headers.get("Range"):
            start = int(matched(r"bytes=(\d+)-", part)[1])
            size = len(file["content"])
            headers = {"Content-Range": f"bytes {start}-{size - 1}/{size}", **version}
            return {"status": 206, "said": file["content"][start:], "headers": headers}
        return {"status": 200, "said": file["content"], "headers": version}

    def _export(self, request, query, number):
        said = f"{self.files[number]['name']} as {query['mimeType']}"
        return {"status": 200, "said": said.encode()}

    def _create(self, request, query):
        about = json.loads(request.body)
        return {"status": 200, "said": shown(self.files[self.add(about["name"], about=about)])}

    def _delete(self, request, query, number):
        if self.files.pop(number, None) is None:
            return trouble(404, f"File not found: {number}.", "notFound")
        return {"status": 204}

    def _about(self, request, query):
        return {"status": 200, "said": {"exportFormats": {DOCUMENT: ["application/pdf", DOCX]}}}

    def _query(self, request, query):
        token = json.loads(request.body or b"{}").get("pageToken")
        said = {"animals": ["bee"]} if token else {"animals": ["ant"], "nextPageToken": "2"}
        return {"status": 200, "said": said}

    def _values(self, request, query, number, cells):
        return {"status": 200, "said": {"range": cells, "values": [["a", "b"], ["1", "2, 3"]]}}

    def _open(self, request, query):
        assert "Authorization" not in request.headers
        return {"status": 200, "said": {"names": {}}}


WORK = {
    "GET /drive/v3/files": Google._list,
    "POST /drive/v3/files": Google._create,
    "GET /(?:download/)?drive/v3/files/([^/]+)/export": Google._export,
    "GET /(?:download/)?drive/v3/files/([^/]+)": Google._get,
    "DELETE /drive/v3/files/([^/]+)": Google._delete,
    "GET /drive/v3/about": Google._about,
    "GET /v4/spreadsheets/([^/]+)/values/(.+)": Google._values,
    "POST /v1/animals:query": Google._query,
    "GET /v1/open": Google._open,
}


def shown(file):
    return {name: value for name, value in file.items() if name not in ("content", "about")}


def matched(pattern, text):
    found = re.fullmatch(pattern, text)
    assert found, f"{text} is not what Google takes"
    return found


def trouble(status, message="Trouble", reason="", headers=None):
    """An error the way Google says it."""
    error = {"code": status, "message": message, "errors": [{"reason": reason}]}
    return {"status": status, "said": {"error": error}, "headers": headers or {}}


def answer(request, status, said=None, headers=None, cut=None):
    """An answer as requests makes it from what comes over the network, or only the start of it."""
    is_json = isinstance(said, dict)
    content = json.dumps(said).encode() if is_json else said or b""
    headers = {"Content-Length": str(len(content)), **(headers or {})}
    if is_json:
        headers["Content-Type"] = "application/json; charset=UTF-8"
    raw = urllib3.HTTPResponse(
        io.BytesIO(content[:cut]), headers, status, preload_content=False, request_method="GET"
    )
    return requests.adapters.HTTPAdapter().build_response(request, raw)
