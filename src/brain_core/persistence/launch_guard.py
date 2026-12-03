"""Trace durable des lancements, refus et arrêts.

La décision est prise dans une transaction verrouillée. Deux passages
simultanés de la même issue ne peuvent pas enregistrer deux lancements.
"""

from __future__ import annotations

import json
import logging
from datetime import datetime, timedelta, timezone

from brain_core.garde import (
    GuardClaim,
    GuardConfig,
    GuardDecision,
    GuardNote,
    GuardRecord,
    GuardStoreError,
    IssueView,
    evaluate,
    observe,
)
from brain_core.persistence.connection import ConnectionProtocol, transaction

_LOG = logging.getLogger("brain_core.garde")
_LOCK = "SELECT pg_advisory_xact_lock(872401)"
_READ = (
    "SELECT issue_number, outcome, reason, recorded_at, issue_state, title, body, "
    "labels, updated_at, attempt FROM launch_guard WHERE repository = %s AND ("
    "issue_number = %s OR attempt = %s OR ("
    "outcome = 'launched' AND recorded_at >= %s AND recorded_at < %s)) "
    "ORDER BY recorded_at DESC"
)
_INSERT = (
    "INSERT INTO launch_guard ("
    "repository, issue_number, outcome, reason, recorded_at, issue_state, title, "
    "body, labels, updated_at, attempt"
    ") VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s::jsonb, %s, %s)"
)


class PostgresLaunchGuard:
    """Garde-fou appuyé sur la connexion déjà ouverte."""

    def __init__(self, connection: ConnectionProtocol, config: GuardConfig) -> None:
        if not isinstance(config, GuardConfig):
            raise GuardStoreError("La trace de relance est illisible.")
        self._connection = connection
        self._config = config
        self._notes: list[GuardNote] = []
        self._taken = 0

    def claim(
        self,
        *,
        repository: str,
        issue_number: int,
        view: IssueView,
        now: datetime,
        attempt: str,
    ) -> GuardDecision:
        """Relit la trace, décide, puis ajoute au plus une ligne."""
        with transaction(self._connection):
            cursor = self._connection.cursor()
            try:
                cursor.execute(_LOCK)
                cursor.fetchone()
                cursor.execute(
                    _READ,
                    (repository, issue_number, attempt, *_utc_bounds(now)),
                )
                records = _records(repository, cursor.fetchall())
                claim = GuardClaim(
                    repository=repository,
                    issue_number=issue_number,
                    view=view,
                    now=now,
                    attempt=attempt,
                )
                decision, insert = evaluate(records, claim, self._config)
                noted = observe(records, claim, self._config, decision, inserted=insert)
                if insert:
                    cursor.execute(
                        _INSERT,
                        (
                            repository,
                            issue_number,
                            decision.outcome,
                            decision.reason,
                            now,
                            view.state,
                            view.title,
                            view.body,
                            json.dumps(list(view.labels)),
                            view.updated_at,
                            attempt,
                        ),
                    )
            finally:
                cursor.close()
        self._notes.append(noted)
        if insert:
            _LOG.info(
                "event=decision outcome=%s reason=%s issue=%s",
                decision.outcome,
                decision.reason,
                decision.issue_number,
            )
        return decision

    def take_notes(self) -> tuple[GuardNote, ...]:
        fresh = tuple(self._notes[self._taken :])
        self._taken = len(self._notes)
        return fresh


def _utc_bounds(moment: datetime) -> tuple[datetime, datetime]:
    if not isinstance(moment, datetime) or moment.tzinfo is None:
        _LOG.error("event=erreur reason=trace_illisible")
        raise GuardStoreError("La trace de relance est illisible.")
    utc = moment.astimezone(timezone.utc)
    start = datetime(utc.year, utc.month, utc.day, tzinfo=timezone.utc)
    return start, start + timedelta(days=1)


def _records(repository: str, rows: object) -> tuple[GuardRecord, ...]:
    if not isinstance(rows, list):
        _LOG.error("event=erreur reason=trace_illisible")
        raise GuardStoreError("La trace de relance est illisible.")
    built: list[GuardRecord] = []
    for row in rows:
        built.append(_record(repository, row))
    return tuple(built)


def _record(repository: str, row: object) -> GuardRecord:
    if not isinstance(row, tuple) or len(row) != 10:
        _LOG.error("event=erreur reason=trace_illisible")
        raise GuardStoreError("La trace de relance est illisible.")
    recorded_at = row[3]
    updated_at = row[8]
    if not isinstance(recorded_at, datetime) or recorded_at.tzinfo is None:
        _LOG.error("event=erreur reason=trace_illisible")
        raise GuardStoreError("La trace de relance est illisible.")
    if updated_at is not None and (
        not isinstance(updated_at, datetime) or updated_at.tzinfo is None
    ):
        _LOG.error("event=erreur reason=trace_illisible")
        raise GuardStoreError("La trace de relance est illisible.")
    labels = _labels(row[7])
    return GuardRecord(
        repository=repository,
        issue_number=int(row[0]),
        outcome=str(row[1]),
        reason=str(row[2]),
        recorded_at=recorded_at,
        view=IssueView(
            title=str(row[5]),
            body=str(row[6]),
            state=str(row[4]),
            labels=labels,
            updated_at=updated_at,
        ),
        attempt=str(row[9]),
    )


def _labels(raw: object) -> tuple[str, ...]:
    if isinstance(raw, str):
        try:
            parsed = json.loads(raw)
        except json.JSONDecodeError:
            _LOG.error("event=erreur reason=trace_illisible")
            raise GuardStoreError("La trace de relance est illisible.") from None
    else:
        parsed = raw
    if not isinstance(parsed, list) or not all(isinstance(item, str) for item in parsed):
        _LOG.error("event=erreur reason=trace_illisible")
        raise GuardStoreError("La trace de relance est illisible.")
    return tuple(parsed)
