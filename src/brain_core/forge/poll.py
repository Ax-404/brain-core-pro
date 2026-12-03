"""Adaptateurs de sondage GitHub et Gitea. L'URL et le jeton viennent de l'appel."""

from __future__ import annotations

import ipaddress
import json
import re
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable, Mapping
from dataclasses import dataclass

from brain_core.forge.github import GitHubForge
from brain_core.garde import SERVICE_ACTOR
from brain_core.sondage import PollPage

FORGE_URL_ENV = "BRAIN_FORGE_URL"
FORGE_TOKEN_ENV = "BRAIN_FORGE_TOKEN"
_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,80}$")
_MISSION = re.compile(r"^mission/[1-9][0-9]{0,8}$")
_TIME = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")
_SHA = re.compile(r"^[0-9a-f]{40}$")
_LOGIN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,38}$")
_PAGE = "50"
_STATUSES = {"success": "ok", "failure": "ko", "error": "ko", "cancelled": "ko", "pending": "wait"}
_MAX_BYTES = 1_000_000


@dataclass(frozen=True)
class HttpBody:
    status: int
    etag: str
    payload: object


class GitHubPoll:
    def __init__(self, forge: GitHubForge) -> None:
        self._forge = forge
        self._prefix = f"/repos/{forge.owner}/{forge.repo}"

    def fetch(self, *, cursor: str, etag: str) -> PollPage:
        del etag
        if not _named(self._forge.owner, self._forge.repo):
            return _empty(400, cursor)
        pulls = self._call(f"{self._prefix}/pulls", cursor)
        failed = _error_page(pulls, cursor)
        if failed is not None:
            return failed
        comments = self._call(f"{self._prefix}/issues/comments", cursor)
        if _error_status(comments) == 404:
            comments = []
        failed = _error_page(comments, cursor)
        if failed is not None:
            return failed
        statuses, failed = self._statuses(_shas(pulls), cursor)
        if failed is not None:
            return failed
        return _assembled(pulls, comments, statuses, cursor, "")

    def _call(self, path: str, cursor: str) -> object:
        params = {"per_page": _PAGE, "state": "all", "sort": "updated", "direction": "asc"}
        if _TIME.fullmatch(cursor):
            params["since"] = cursor
        return self._forge.read_json(path, params)

    def _statuses(self, shas: tuple[str, ...], cursor: str) -> tuple[tuple[object, ...], PollPage | None]:
        found: list[object] = []
        for sha in shas[:10]:
            payload = self._forge.read_json(f"{self._prefix}/commits/{sha}/status", None)
            failed = _error_page(payload, cursor)
            if failed is not None and failed.status != 404:
                return (), failed
            if failed is None:
                found.append(payload)
        return tuple(found), None


class GiteaPoll:
    def __init__(self, get: Callable[[str, Mapping[str, str], str], HttpBody], *, owner: str, repo: str) -> None:
        self._get = get
        self._prefix = f"/api/v1/repos/{owner}/{repo}"
        self._owner = owner
        self._repo = repo

    def fetch(self, *, cursor: str, etag: str) -> PollPage:
        if not _named(self._owner, self._repo):
            return _empty(400, cursor)
        params = {"state": "all", "limit": _PAGE}
        if _TIME.fullmatch(cursor):
            params["since"] = cursor
        pulls = self._get(f"{self._prefix}/pulls", params, etag)
        failed = _http_page(pulls, cursor)
        if failed is not None:
            return failed
        comments = self._get(f"{self._prefix}/issues/comments", params, etag)
        if comments.status == 404:
            comments = HttpBody(200, comments.etag, [])
        failed = _http_page(comments, cursor)
        if failed is not None:
            return failed
        return _assembled(pulls.payload, comments.payload, (), cursor, pulls.etag)


def gitea_get(
    environ: Mapping[str, str],
    opener: Callable[[urllib.request.Request], object] | None = None,
) -> Callable[[str, Mapping[str, str], str], HttpBody]:
    def get(path: str, params: Mapping[str, str], etag: str) -> HttpBody:
        base = _base(environ.get(FORGE_URL_ENV, ""))
        token = environ.get(FORGE_TOKEN_ENV, "").strip()
        if base is None or not token or path.startswith(("http://", "https://", "//")):
            return HttpBody(401, "", None)
        return _send(base, token, path, params, etag, opener)

    return get


def gitea_poll(environ: Mapping[str, str], *, owner: str, repo: str) -> GiteaPoll | None:
    if not environ.get(FORGE_URL_ENV, "").strip() or not environ.get(FORGE_TOKEN_ENV, "").strip():
        return None
    return GiteaPoll(gitea_get(environ), owner=owner, repo=repo)


def github_poll(forge: GitHubForge) -> GitHubPoll:
    return GitHubPoll(forge)


def _assembled(issues: object, comments: object, statuses: tuple[object, ...], cursor: str, etag: str) -> PollPage:
    issue_items, latest, issue_count = _collect(issues, cursor, True)
    comment_items, latest, comment_count = _collect(comments, latest, False)
    ci_items = tuple(item for item in (_status(item) for item in statuses) if item)
    more = issue_count >= int(_PAGE) or comment_count >= int(_PAGE)
    return PollPage(200, etag, latest, more, issue_items + comment_items + ci_items)


def _collect(payload: object, cursor: str, pull: bool) -> tuple[tuple[object, ...], str, int]:
    rows = payload if isinstance(payload, list) else []
    items: list[object] = []
    latest = cursor if _TIME.fullmatch(cursor) else ""
    for row in rows:
        if not isinstance(row, Mapping):
            continue
        converted = _pull(row) if pull else _comment(row)
        items.extend(converted if isinstance(converted, tuple) else (converted,))
        latest = _later(latest, row.get("updated_at"))
        latest = _later(latest, row.get("created_at"))
    return tuple(items), latest, len(rows)


def _pull(row: Mapping[str, object]) -> tuple[object, ...]:
    number = _number(row.get("number"))
    ref, sha = _head(row.get("head"))
    issue = _mission(ref)
    if number is None or issue is None or not _is_pull(row):
        return ()
    found = [_item(f"push:{sha}", "push", issue, number, sha, "")] if sha else []
    if _merged(row):
        found.append(_item(f"merged:{number}", "merged", issue, number, sha, ""))
    elif row.get("state") == "closed":
        found.append(_item(f"closed:{number}", "closed", issue, number, sha, ""))
    return tuple(found)


def _comment(row: Mapping[str, object]) -> object:
    number = _number(row.get("id"))
    issue = _number(row.get("issue_number"))
    if issue is None:
        issue = _number(_tail(row.get("issue_url")))
    login = _login(row.get("user"))
    if number is None or issue is None or login is None:
        return {"id": "x", "kind": "nope"}
    code = "service" if login == SERVICE_ACTOR else "human"
    return {"id": f"comment:{number}", "kind": "comment", "issue": issue, "code": code}


def _status(payload: object) -> object:
    if not isinstance(payload, Mapping):
        return {}
    sha = payload.get("sha")
    state = payload.get("state")
    if not isinstance(sha, str) or _SHA.fullmatch(sha) is None or not isinstance(state, str):
        return {}
    if state not in _STATUSES:
        return {}
    return _item(f"ci:{sha}:{state}", "ci", None, None, sha, _STATUSES[state])


def _item(event_id: str, kind: str, issue: int | None, pull: int | None, sha: str, code: str) -> dict[str, object]:
    payload: dict[str, object] = {"id": event_id, "kind": kind, "sha": sha, "code": code}
    if issue is not None:
        payload["issue"] = issue
    if pull is not None:
        payload["pull"] = pull
    return payload


def _head(value: object) -> tuple[str, str]:
    if not isinstance(value, Mapping):
        return "", ""
    raw_ref = value.get("ref")
    raw_sha = value.get("sha")
    ref = raw_ref if isinstance(raw_ref, str) else ""
    sha = raw_sha if isinstance(raw_sha, str) and _SHA.fullmatch(raw_sha) else ""
    return ref, sha


def _shas(payload: object) -> tuple[str, ...]:
    if not isinstance(payload, list):
        return ()
    return tuple(_head(row.get("head"))[1] for row in payload if isinstance(row, Mapping) and _head(row.get("head"))[1])


def _is_pull(row: Mapping[str, object]) -> bool:
    head = isinstance(row.get("head"), Mapping) or isinstance(row.get("pull_request"), Mapping)
    return head or type(row.get("merged")) is bool


def _merged(row: Mapping[str, object]) -> bool:
    stamp = row.get("merged_at")
    return row.get("merged") is True or (isinstance(stamp, str) and bool(stamp.strip()))


def _mission(ref: str) -> int | None:
    if _MISSION.fullmatch(ref) is None:
        return None
    return int(ref.rsplit("/", 1)[-1])


def _login(value: object) -> str | None:
    if not isinstance(value, Mapping):
        return None
    login = value.get("login")
    allowed = login == SERVICE_ACTOR or (isinstance(login, str) and _LOGIN.fullmatch(login) is not None)
    if isinstance(login, str) and allowed and "://" not in login:
        return login
    return None


def _tail(value: object) -> object:
    if isinstance(value, str) and value and " " not in value:
        return value.rsplit("/", 1)[-1]
    return None


def _number(value: object) -> int | None:
    if type(value) is int and value > 0:
        return value
    if isinstance(value, str) and value.isdigit() and not value.startswith("0"):
        return int(value)
    return None


def _later(current: str, value: object) -> str:
    if isinstance(value, str) and _TIME.fullmatch(value) and value > current:
        return value
    return current


def _named(owner: str, repo: str) -> bool:
    return _NAME.fullmatch(owner) is not None and _NAME.fullmatch(repo) is not None


def _error_status(payload: object) -> int | None:
    if isinstance(payload, Mapping) and "body" in payload and type(payload.get("status")) is int:
        return payload["status"]
    return None


def _error_page(payload: object, cursor: str) -> PollPage | None:
    status = _error_status(payload)
    if status is None:
        return None
    return _empty(status, cursor)


def _http_page(body: HttpBody, cursor: str) -> PollPage | None:
    if body.status == 200:
        return None
    return PollPage(body.status, body.etag, cursor, False, ())


def _empty(status: int, cursor: str) -> PollPage:
    return PollPage(status, "", cursor, False, ())


def _send(
    base: str,
    token: str,
    path: str,
    params: Mapping[str, str],
    etag: str,
    opener: Callable[[urllib.request.Request], object] | None,
) -> HttpBody:
    left = base if base.endswith("/") else f"{base}/"
    right = path[1:] if path.startswith("/") else path
    url = urllib.parse.urljoin(left, right)
    if params:
        url = f"{url}?{urllib.parse.urlencode(params)}"
    headers = {"Accept": "application/json", "Authorization": f"Bearer {token}"}
    if etag:
        headers["If-None-Match"] = etag
    request = urllib.request.Request(url, headers=headers, method="GET")
    send = urllib.request.urlopen if opener is None else opener
    try:
        response = send(request)
    except urllib.error.HTTPError as exc:
        code = exc.code if type(exc.code) is int else 503
        return HttpBody(code, _tag(getattr(exc, "headers", None)), None)
    return _read(response)


def _read(response: object) -> HttpBody:
    reader = getattr(response, "read", None)
    closer = getattr(response, "close", None)
    try:
        if not callable(reader):
            return HttpBody(502, "", None)
        raw = reader(_MAX_BYTES + 1)
        if not isinstance(raw, (bytes, bytearray)) or len(raw) > _MAX_BYTES:
            return HttpBody(502, "", None)
        try:
            parsed = json.loads(bytes(raw).decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            return HttpBody(502, "", None)
        return HttpBody(200, _tag(getattr(response, "headers", None)), parsed)
    finally:
        if callable(closer):
            closer()


def _base(value: object) -> str | None:
    if not isinstance(value, str) or not value.strip():
        return None
    parsed = urllib.parse.urlsplit(value.strip())
    host = parsed.hostname or ""
    if parsed.scheme != "https" or parsed.username or parsed.password or parsed.query or parsed.path not in {"", "/"}:
        return None
    if not host or host == "localhost" or "." not in host:
        return None
    try:
        ipaddress.ip_address(host)
    except ValueError:
        return value.strip()
    return None


def _tag(headers: object) -> str:
    getter = getattr(headers, "get", None)
    raw = getter("ETag") if callable(getter) else None
    if isinstance(raw, str) and len(raw) <= 200 and "://" not in raw:
        return raw
    return ""
