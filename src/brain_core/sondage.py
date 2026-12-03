"""Sondage sortant : curseur, repli, déduplication. Aucune écoute entrante."""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Protocol

_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.:-]{0,79}$")
_SHA = re.compile(r"^[0-9a-f]{40}$")
_UNLIMITED = frozenset({"illimité", "illimite", "unlimited", "inf", "infinity", "infini"})
KINDS = frozenset({"push", "merged", "closed", "comment", "ci"})
CODES = frozenset({"human", "service", "ok", "ko", "wait"})
INTERVAL_ENV = "BRAIN_POLL_INTERVAL_SECONDS"
BACKOFF_ENV = "BRAIN_POLL_BACKOFF_SECONDS"
DEFAULT_INTERVAL_SECONDS = 60
DEFAULT_BACKOFF_SECONDS = 30
MAX_INTERVAL_SECONDS = 86400
MAX_BACKOFF_SECONDS = 900
MAX_PAGES = 5
MAX_ITEMS = 160
_NUMBER_LIMIT = 1_000_000_000


class PollConfigError(Exception):
    pass


@dataclass(frozen=True)
class PollConfig:
    interval_seconds: int = DEFAULT_INTERVAL_SECONDS
    backoff_seconds: int = DEFAULT_BACKOFF_SECONDS

    def __post_init__(self) -> None:
        _bound(self.interval_seconds, MAX_INTERVAL_SECONDS)
        _bound(self.backoff_seconds, MAX_BACKOFF_SECONDS)


@dataclass(frozen=True)
class PollPage:
    status: int
    etag: str
    cursor: str
    more: bool
    items: tuple[object, ...]


@dataclass(frozen=True)
class PollEvent:
    event_id: str
    kind: str
    issue: int | None
    pull: int | None
    sha: str
    code: str


@dataclass(frozen=True)
class PollDecision:
    decision: str
    reason: str
    event: str
    issue: int
    pull: int
    sha: str


@dataclass(frozen=True)
class PollState:
    cursor: str = ""
    etag: str = ""
    backoff: int = 0
    next_at: datetime | None = None
    events: tuple[PollEvent, ...] = ()


class PollStore(Protocol):
    def load(self) -> PollState: ...

    def save(self, state: PollState) -> None: ...


class MemoryStore:
    def __init__(self) -> None:
        self._state = PollState()

    def load(self) -> PollState:
        return self._state

    def save(self, state: PollState) -> None:
        if not isinstance(state, PollState):
            raise PollConfigError("Le curseur de sondage est illisible.")
        self._state = state


class PollSource(Protocol):
    def fetch(self, *, cursor: str, etag: str) -> PollPage: ...


def config_from_env(environ: Mapping[str, str]) -> PollConfig:
    return PollConfig(
        interval_seconds=_setting(environ, INTERVAL_ENV, DEFAULT_INTERVAL_SECONDS),
        backoff_seconds=_setting(environ, BACKOFF_ENV, DEFAULT_BACKOFF_SECONDS),
    )


def closures(events: tuple[PollEvent, ...]) -> dict[int, str]:
    heads: dict[str, int] = {}
    closed: dict[int, str] = {}
    for item in events:
        _fold(item, heads, closed)
    return closed


def stored_closures(store: PollStore) -> dict[int, str]:
    return closures(store.load().events)


def decision_rows(
    decisions: tuple[PollDecision, ...],
) -> tuple[tuple[str, str, str, int, int, str], ...]:
    return tuple((item.decision, item.reason, item.event, item.issue, item.pull, item.sha) for item in decisions)


def poll_once(
    source: PollSource,
    store: PollStore,
    *,
    now: datetime,
    config: PollConfig,
) -> tuple[PollDecision, ...]:
    if not isinstance(config, PollConfig):
        raise PollConfigError("Le sondage est illisible.")
    state = store.load()
    if state.next_at is not None and now < state.next_at:
        reason = "backoff" if state.backoff else "interval"
        return (PollDecision("attente", reason, "", 0, 0, ""),)
    cursor, etag = state.cursor, state.etag
    known = {item.event_id for item in state.events}
    events = list(state.events)
    decisions: list[PollDecision] = []
    failure = False
    for _ in range(MAX_PAGES):
        page = source.fetch(cursor=cursor, etag=etag)
        if not isinstance(page, PollPage):
            page = PollPage(503, "", cursor, False, ())
        step_cursor, step_etag, stop, failure = _consume(page, cursor, etag, known, events, decisions)
        cursor, etag = step_cursor, step_etag
        if stop:
            break
    delay = config.interval_seconds if not failure else _grow(state.backoff, config.backoff_seconds)
    store.save(PollState(cursor, etag, 0 if not failure else delay, now + timedelta(seconds=delay), tuple(events)))
    return tuple(decisions)


def _consume(
    page: PollPage,
    cursor: str,
    etag: str,
    known: set[str],
    events: list[PollEvent],
    decisions: list[PollDecision],
) -> tuple[str, str, bool, bool]:
    if page.status == 304:
        decisions.append(PollDecision("attente", "not_modified", "", 0, 0, ""))
        return cursor, etag, True, False
    failed = _failed(page.status)
    if failed is not None:
        decisions.append(failed)
        return cursor, etag, True, True
    if len(page.items) > MAX_ITEMS:
        decisions.append(PollDecision("refus", "hostile", "", 0, 0, ""))
        return cursor, etag, True, True
    _accept(page.items, known, events, decisions)
    nxt = page.cursor if _token(page.cursor) else cursor
    tag = page.etag if _token(page.etag) else etag
    return nxt, tag, (not page.more) or nxt == cursor, False


def _accept(items: tuple[object, ...], known: set[str], events: list[PollEvent], decisions: list[PollDecision]) -> None:
    for item in items:
        event = _event(item)
        if event is None:
            decisions.append(PollDecision("refus", "hostile", "", 0, 0, ""))
            continue
        issue = 0 if event.issue is None else event.issue
        pull = 0 if event.pull is None else event.pull
        if event.event_id in known:
            decisions.append(PollDecision("ignore", "duplicate", event.event_id, issue, pull, event.sha))
            continue
        known.add(event.event_id)
        events.append(event)
        decisions.append(PollDecision("pose", event.kind, event.event_id, issue, pull, event.sha))


def _failed(status: int) -> PollDecision | None:
    if status in {401, 403}:
        return PollDecision("refus", "permission", "", 0, 0, "")
    if status == 429:
        return PollDecision("echec", "rate", "", 0, 0, "")
    if status != 200:
        return PollDecision("echec", "unavailable", "", 0, 0, "")
    return None


def _event(item: object) -> PollEvent | None:
    if not isinstance(item, Mapping):
        return None
    event_id = item.get("id")
    kind = item.get("kind")
    if not isinstance(event_id, str) or _ID.fullmatch(event_id) is None or "://" in event_id:
        return None
    if not isinstance(kind, str) or kind not in KINDS:
        return None
    issue_ok, issue = _optional_number(item.get("issue"))
    pull_ok, pull = _optional_number(item.get("pull"))
    sha = _sha(item.get("sha"))
    code = _field_code(item.get("code"))
    if not issue_ok or not pull_ok or sha is None or code is None:
        return None
    return PollEvent(event_id, kind, issue, pull, sha, code)


def _optional_number(value: object) -> tuple[bool, int | None]:
    if value is None:
        return True, None
    if type(value) is int and 0 < value <= _NUMBER_LIMIT:
        return True, value
    return False, None


def _sha(value: object) -> str | None:
    if value is None or value == "":
        return ""
    if isinstance(value, str) and _SHA.fullmatch(value) is not None:
        return value
    return None


def _field_code(value: object) -> str | None:
    if value is None or value == "":
        return ""
    if isinstance(value, str) and value in CODES:
        return value
    return None


def _fold(item: PollEvent, heads: dict[str, int], closed: dict[int, str]) -> None:
    if item.kind == "push" and item.issue is not None and item.sha:
        heads[item.sha] = item.issue
        if closed.get(item.issue) == "verified":
            del closed[item.issue]
        return
    if item.kind == "merged" and item.issue is not None:
        closed[item.issue] = "merged"
        return
    if item.kind != "ci":
        return
    issue = item.issue if item.issue is not None else heads.get(item.sha)
    if issue is None or closed.get(issue) == "merged":
        return
    if item.code == "ok":
        closed[issue] = "verified"
    elif item.code == "ko" and issue in closed:
        del closed[issue]


def _token(value: str) -> bool:
    return isinstance(value, str) and len(value) <= 200 and "://" not in value and "@" not in value


def _grow(current: int, base: int) -> int:
    step = base if current <= 0 else current * 2
    if step > MAX_BACKOFF_SECONDS:
        return MAX_BACKOFF_SECONDS
    return step


def _bound(value: int, ceiling: int) -> None:
    if type(value) is not int or value <= 0 or value > ceiling:
        raise PollConfigError("Le sondage exige un entier strictement positif.")


def _setting(environ: Mapping[str, str], key: str, default: int) -> int:
    raw = environ.get(key)
    if raw is None or (isinstance(raw, str) and not raw.strip()):
        return default
    if not isinstance(raw, str) or raw.strip().casefold() in _UNLIMITED:
        raise PollConfigError("Le sondage refuse une valeur illimitée.")
    try:
        parsed = int(raw.strip())
    except ValueError:
        raise PollConfigError("Le sondage exige un entier strictement positif.") from None
    return parsed
