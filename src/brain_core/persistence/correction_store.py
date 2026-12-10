"""Compteur durable des corrections. La décision reste dans une transaction."""

from __future__ import annotations

from datetime import datetime

from brain_core.corrections import (
    AlertPort,
    AttemptRecord,
    CorrectionDecision,
    CorrectionError,
    CorrectionEscalation,
    CorrectionRequest,
    CorrectionSignal,
    JournalAlert,
    Transition,
    _Book,
    _State,
    decide,
    repository_name,
    resets,
    target,
)
from brain_core.garde import GuardDecision
from brain_core.persistence.connection import ConnectionProtocol, transaction


_LOCK = "SELECT pg_advisory_xact_lock(872410)"
_READ_COUNTER = (
    "SELECT attempts, last_attempt_at, blocked FROM correction_counter "
    "WHERE repository = %s AND subject_kind = %s AND subject_number = %s"
)
_READ_ATTEMPT = (
    "SELECT source, outcome, recorded_at FROM correction_attempt "
    "WHERE repository = %s AND subject_kind = %s AND subject_number = %s AND attempt = %s"
)
_READ_BLOCKED = (
    "SELECT blocked FROM correction_counter "
    "WHERE repository = %s AND subject_kind = 'issue' AND subject_number = %s"
)
_UPSERT = (
    "INSERT INTO correction_counter ("
    "repository, subject_kind, subject_number, attempts, last_attempt_at, blocked"
    ") VALUES (%s, %s, %s, %s, %s, %s) ON CONFLICT (repository, subject_kind, subject_number) "
    "DO UPDATE SET attempts = EXCLUDED.attempts, last_attempt_at = EXCLUDED.last_attempt_at, "
    "blocked = EXCLUDED.blocked"
)
_INSERT = (
    "INSERT INTO correction_attempt ("
    "repository, subject_kind, subject_number, attempt, source, outcome, recorded_at"
    ") VALUES (%s, %s, %s, %s, %s, %s, %s)"
)


class PostgresCorrectionStore(_Book):
    """Relit le compteur après redémarrage. Deux passages prennent le verrou."""

    def __init__(
        self,
        connection: ConnectionProtocol,
        repository: str,
        alert: AlertPort | None = None,
    ) -> None:
        super().__init__()
        if not isinstance(connection, ConnectionProtocol):
            raise CorrectionError("Le compteur de corrections est illisible.")
        self._connection = connection
        self._repository = repository_name(repository)
        self._alert: AlertPort = JournalAlert() if alert is None else alert

    def note(self, request: CorrectionRequest) -> CorrectionDecision:
        with transaction(self._connection):
            decision, escalation = self._note(request)
        if escalation is not None:
            self._alert.emit(escalation)
        return decision

    def observe(self, kind: str, number: int, signals: tuple[CorrectionSignal, ...]) -> None:
        checked, subject = target(kind, number)
        with transaction(self._connection):
            self._observe(checked, subject, signals)

    def refusal(self, issue_number: int) -> GuardDecision | None:
        if type(issue_number) is not int or issue_number <= 0:
            raise CorrectionError("La cible du compteur est illisible.")
        with transaction(self._connection):
            blocked = self._blocked(issue_number)
        if not blocked:
            return None
        return self.remember(issue_number)

    def _note(self, request: CorrectionRequest) -> tuple[CorrectionDecision, CorrectionEscalation | None]:
        cursor = self._connection.cursor()
        try:
            cursor.execute(_LOCK)
            cursor.fetchone()
            cursor.execute(_READ_COUNTER, (self._repository, request.kind, request.number))
            state = _counter(cursor.fetchone())
            cursor.execute(
                _READ_ATTEMPT,
                (self._repository, request.kind, request.number, request.attempt),
            )
            result = decide(state, _attempt(cursor.fetchone(), request.attempt), request)
            self._save(cursor, request.kind, request.number, result)
        finally:
            cursor.close()
        escalation = result.escalation if result.alert else None
        return result.decision, escalation

    def _observe(self, kind: str, number: int, signals: tuple[CorrectionSignal, ...]) -> None:
        cursor = self._connection.cursor()
        try:
            cursor.execute(_LOCK)
            cursor.fetchone()
            cursor.execute(_READ_COUNTER, (self._repository, kind, number))
            state = _counter(cursor.fetchone())
            if not resets(state.last_at, signals):
                return
            cursor.execute(_UPSERT, (self._repository, kind, number, 0, None, False))
        finally:
            cursor.close()

    def _blocked(self, issue_number: int) -> bool:
        cursor = self._connection.cursor()
        try:
            cursor.execute(_READ_BLOCKED, (self._repository, issue_number))
            row = cursor.fetchone()
        finally:
            cursor.close()
        if row is None:
            return False
        if not isinstance(row, tuple) or len(row) != 1 or type(row[0]) is not bool:
            raise CorrectionError("Le compteur de corrections est illisible.")
        return row[0]

    def _save(self, cursor: object, kind: str, number: int, result: Transition) -> None:
        execute = getattr(cursor, "execute", None)
        if not callable(execute):
            raise CorrectionError("Le compteur de corrections est illisible.")
        if not result.changed and result.record is None:
            return
        execute(
            _UPSERT,
            (self._repository, kind, number, result.attempts, result.last_at, result.blocked),
        )
        record = result.record
        if record is None:
            return
        execute(
            _INSERT,
            (
                self._repository,
                kind,
                number,
                record.attempt,
                record.source,
                record.outcome,
                record.recorded_at,
            ),
        )


def _counter(row: object) -> _State:
    if row is None:
        return _State(0, None, False)
    if not isinstance(row, tuple) or len(row) != 3:
        raise CorrectionError("Le compteur de corrections est illisible.")
    attempts, last_at, blocked = row
    if type(attempts) is not int or type(blocked) is not bool:
        raise CorrectionError("Le compteur de corrections est illisible.")
    if attempts < 0 or attempts > 2:
        raise CorrectionError("Le compteur de corrections est illisible.")
    if last_at is not None and (not isinstance(last_at, datetime) or last_at.tzinfo is None):
        raise CorrectionError("Le compteur de corrections est illisible.")
    return _State(attempts, last_at, blocked)


def _attempt(row: object, attempt: str) -> AttemptRecord | None:
    if row is None:
        return None
    if not isinstance(row, tuple) or len(row) != 3:
        raise CorrectionError("Le compteur de corrections est illisible.")
    source, outcome, recorded = row
    if not isinstance(source, str) or not isinstance(outcome, str):
        raise CorrectionError("Le compteur de corrections est illisible.")
    if not isinstance(recorded, datetime) or recorded.tzinfo is None:
        raise CorrectionError("Le compteur de corrections est illisible.")
    return AttemptRecord(attempt, source, outcome, recorded)
