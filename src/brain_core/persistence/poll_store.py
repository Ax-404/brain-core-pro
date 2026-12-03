"""Curseur de sondage en base. Aucun corps d'événement n'est enregistré."""

from __future__ import annotations

from datetime import datetime, timezone

from brain_core.persistence.connection import ConnectionProtocol, transaction
from brain_core.sondage import KINDS, PollEvent, PollState

_FORGES = frozenset({"github", "gitea"})
_READ_CURSOR = (
    "SELECT cursor_value, etag, backoff_seconds, next_attempt_at "
    "FROM poll_cursor WHERE repository = %s AND forge = %s"
)
_READ_EVENTS = (
    "SELECT event_id, kind, issue_number, pull_number, sha, code "
    "FROM poll_event WHERE repository = %s AND forge = %s ORDER BY seq ASC"
)
_UPSERT_CURSOR = (
    "INSERT INTO poll_cursor ("
    "repository, forge, cursor_value, etag, backoff_seconds, next_attempt_at"
    ") VALUES (%s, %s, %s, %s, %s, %s) "
    "ON CONFLICT (repository, forge) DO UPDATE SET "
    "cursor_value = EXCLUDED.cursor_value, etag = EXCLUDED.etag, "
    "backoff_seconds = EXCLUDED.backoff_seconds, "
    "next_attempt_at = EXCLUDED.next_attempt_at"
)
_INSERT_EVENT = (
    "INSERT INTO poll_event ("
    "repository, forge, event_id, kind, issue_number, pull_number, sha, code"
    ") VALUES (%s, %s, %s, %s, %s, %s, %s, %s) "
    "ON CONFLICT (repository, forge, event_id) DO NOTHING"
)


class PollStoreError(Exception):
    pass


class PostgresPollStore:
    """Relit le curseur après un redémarrage du processus."""

    def __init__(self, connection: ConnectionProtocol, repository: str, forge: str) -> None:
        if forge not in _FORGES or not _repository(repository):
            raise PollStoreError("Le curseur de sondage est illisible.")
        self._connection = connection
        self._repository = repository
        self._forge = forge

    def load(self) -> PollState:
        with transaction(self._connection):
            cursor = self._connection.cursor()
            try:
                cursor.execute(_READ_CURSOR, (self._repository, self._forge))
                row = cursor.fetchone()
                cursor.execute(_READ_EVENTS, (self._repository, self._forge))
                rows = cursor.fetchall()
            finally:
                cursor.close()
        return _state(row, rows)

    def save(self, state: PollState) -> None:
        if not isinstance(state, PollState):
            raise PollStoreError("Le curseur de sondage est illisible.")
        with transaction(self._connection):
            cursor = self._connection.cursor()
            try:
                cursor.execute(_UPSERT_CURSOR, _cursor_params(self._repository, self._forge, state))
                for item in state.events:
                    cursor.execute(_INSERT_EVENT, _event_params(self._repository, self._forge, item))
            finally:
                cursor.close()


def _repository(value: str) -> bool:
    return (
        isinstance(value, str)
        and bool(value.strip())
        and len(value) <= 200
        and "://" not in value
        and "@" not in value
        and " " not in value
    )


def _state(row: object, rows: object) -> PollState:
    cursor = etag = ""
    backoff = 0
    nxt: datetime | None = None
    if isinstance(row, tuple) and len(row) == 4:
        cursor, etag, backoff, nxt = _text(row[0]), _text(row[1]), _backoff(row[2]), _moment(row[3])
    return PollState(cursor=cursor, etag=etag, backoff=backoff, next_at=nxt, events=_events(rows))


def _events(rows: object) -> tuple[PollEvent, ...]:
    if not isinstance(rows, list):
        return ()
    found: list[PollEvent] = []
    for row in rows:
        if not isinstance(row, tuple) or len(row) != 6:
            continue
        event_id, kind, sha, code = _text(row[0]), _text(row[1]), _text(row[4]), _text(row[5])
        if event_id and kind in KINDS:
            found.append(PollEvent(event_id, kind, _number(row[2]), _number(row[3]), sha, code))
    return tuple(found)


def _cursor_params(repository: str, forge: str, state: PollState) -> tuple[object, ...]:
    return (repository, forge, state.cursor, state.etag, state.backoff, state.next_at)


def _event_params(repository: str, forge: str, item: PollEvent) -> tuple[object, ...]:
    return (repository, forge, item.event_id, item.kind, item.issue, item.pull, item.sha, item.code)


def _text(value: object) -> str:
    return value if isinstance(value, str) else ""


def _number(value: object) -> int | None:
    if type(value) is int and value > 0:
        return value
    return None


def _backoff(value: object) -> int:
    if type(value) is int and value >= 0:
        return value
    return 0


def _moment(value: object) -> datetime | None:
    if not isinstance(value, datetime):
        return None
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value
