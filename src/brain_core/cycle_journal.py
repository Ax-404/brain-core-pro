"""Une ligne JSON par issue évaluée, puis la synthèse du cycle.

Les décisions de lancement ne sont pas recalculées ici. Les motifs du
garde-fou sont traduits en codes stables. Ni titre, ni corps, ni adresse.
"""

from __future__ import annotations

import json
import logging
import re
from collections.abc import Mapping
from datetime import datetime, timezone
from uuid import uuid4

from brain_core.contracts.mission import MissionStatus
from brain_core.garde import GuardNote
from brain_core.lecture.reader import CycleReading, QualifiedIssue
from brain_core.orchestrateur.tick import TickResult
from brain_core.statut import CONTEXT, StatusDecision, sha_ok

_LOG = logging.getLogger("brain_core.cycle_journal")
_REASON = {
    "delai_non_ecoule": "min_interval",
    "plafond_journalier": "daily_cap",
    "sans_base": "no_database",
    "sans_evenement_humain": "no_human_event",
    "premier": "first_launch",
    "evenement_humain": "human_event",
    "brief_incomplet": "brief_incomplet",
    "plafond_corrections": "plafond_corrections",
}


def write_cycle(
    *,
    repository: str,
    cycle: CycleReading,
    tick: TickResult | None,
    notes: tuple[GuardNote, ...],
    closed: Mapping[int, str] | None = None,
    statuses: tuple[StatusDecision, ...] = (),
    connection: object | None = None,
) -> None:
    """Écrit les lignes du cycle déjà décidé."""
    cycle_id = uuid4().hex
    stamp = _stamp(cycle.read_at)
    repo = _repository(repository)
    entries = _entries(cycle, tick, notes, closed)
    for number, decision, reason, count, nxt in entries:
        _emit(
            {
                "kind": "issue",
                "ts": stamp,
                "cycle": cycle_id,
                "repository": repo,
                "issue": number,
                "decision": decision,
                "reason": reason,
                "launches_today": count,
                "next_launch_at": None if nxt is None else _stamp(nxt),
            }
        )
    for item in statuses:
        _emit(_status_line(item, stamp, cycle_id, repo))
    summary: dict[str, object] = {
        "kind": "summary",
        "ts": stamp,
        "cycle": cycle_id,
        "repository": repo,
        "seen": len(entries),
        "launched": _count(entries, "launch"),
        "refused": _count(entries, "refuse"),
        "waiting": _count(entries, "wait"),
    }
    if cycle.halt_cause is not None:
        summary["halt_cause"] = str(cycle.halt_cause)
    _emit(summary)
    target = _persistable(connection)
    if target is not None:
        store_summary(target, summary)


def _entries(
    cycle: CycleReading,
    tick: TickResult | None,
    notes: tuple[GuardNote, ...],
    closed: Mapping[int, str] | None,
) -> tuple[tuple[int, str, str, int, datetime | None], ...]:
    by_number = {note.issue_number: note for note in notes}
    daily = max((note.launches_today for note in notes), default=0)
    rows: list[tuple[int, str, str, int, datetime | None]] = []
    ordered = sorted(cycle.qualified, key=lambda item: item.ref.number)
    for item in ordered:
        held = None if closed is None else closed.get(item.ref.number)
        if held in {"verified", "merged"} and _eligible(item, cycle):
            rows.append((item.ref.number, "refuse", held, daily, None))
            continue
        note = by_number.get(item.ref.number)
        if note is not None:
            rows.append((item.ref.number, *_from_note(note)))
            continue
        rows.append((item.ref.number, *_without_note(item, cycle, tick, notes, daily)))
    return tuple(rows)


def _eligible(item: QualifiedIssue, cycle: CycleReading) -> bool:
    return not cycle.halted and item.decision.status is MissionStatus.ELIGIBLE


def _status_line(
    item: StatusDecision,
    stamp: str,
    cycle_id: str,
    repo: str,
) -> dict[str, object]:
    payload: dict[str, object] = {
        "kind": "status",
        "ts": stamp,
        "cycle": cycle_id,
        "repository": repo,
        "decision": item.decision,
        "reason": item.reason,
        "context": CONTEXT,
    }
    if item.pull > 0:
        payload["pull"] = item.pull
    if sha_ok(item.sha):
        payload["sha"] = item.sha
    if item.issue is not None:
        payload["issue"] = item.issue
    return payload


def _from_note(note: GuardNote) -> tuple[str, str, int, datetime | None]:
    decision = "launch" if note.outcome == "launched" else "refuse"
    return decision, _REASON.get(note.reason, "policy"), note.launches_today, note.next_launch_at


def _without_note(
    item: QualifiedIssue,
    cycle: CycleReading,
    tick: TickResult | None,
    notes: tuple[GuardNote, ...],
    daily: int,
) -> tuple[str, str, int, datetime | None]:
    if cycle.halted or item.decision.status is not MissionStatus.ELIGIBLE:
        if item.decision.status is MissionStatus.WAITING_PROPOSITION and not cycle.halted:
            return "wait", "policy", daily, None
        return "refuse", "policy", daily, None
    stopped = _stopped(notes)
    if stopped is not None:
        return (
            "refuse",
            _REASON.get(stopped.reason, "policy"),
            daily,
            stopped.next_launch_at,
        )
    if tick is None:
        return "refuse", "policy", daily, None
    return "wait", "already_running", daily, None


def _stopped(notes: tuple[GuardNote, ...]) -> GuardNote | None:
    for note in notes:
        if note.outcome == "stopped":
            return note
    return None


def _count(
    entries: tuple[tuple[int, str, str, int, datetime | None], ...],
    decision: str,
) -> int:
    return sum(1 for entry in entries if entry[1] == decision)


def _repository(value: str) -> str:
    if (
        isinstance(value, str)
        and value.strip()
        and "://" not in value
        and "@" not in value
        and " " not in value
    ):
        return value.strip()
    return ""


def _stamp(moment: datetime) -> str:
    return moment.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def read_summary(connection: object) -> Mapping[str, object] | None:
    """Dernière ligne ``kind`` ``summary`` en base. Aucune écriture."""
    if not _table(connection, "cycle_journal"):
        return None
    row = _one(connection, "SELECT payload FROM cycle_journal ORDER BY id DESC LIMIT 1")
    _rollback(connection)
    payload = _payload(row[0]) if row else None
    if payload is None or payload.get("kind") != "summary" or "halt_cause" in payload:
        return None
    return payload


def store_summary(connection: object, payload: Mapping[str, object]) -> None:
    """Ajoute une synthèse si la table existe déjà. Ne la crée pas."""
    try:
        if not _table(connection, "cycle_journal"):
            return
        from brain_core.persistence.connection import transaction

        with transaction(connection):  # type: ignore[arg-type]
            cursor = connection.cursor()  # type: ignore[attr-defined]
            try:
                cursor.execute(
                    "INSERT INTO cycle_journal (payload) VALUES (%s::jsonb)",
                    (json.dumps(payload, ensure_ascii=True, sort_keys=True),),
                )
            finally:
                cursor.close()
    except Exception:
        _rollback(connection)


def _persistable(connection: object | None) -> object | None:
    """Connexion réelle sous un éventuel ``SwappableConnection``, si persistable."""
    if connection is None:
        return None
    current = connection
    from brain_core.persistence.reconnexion import SwappableConnection

    if isinstance(current, SwappableConnection):
        current = current.underlying()
    module = type(current).__module__
    if module.startswith("psycopg") or hasattr(current, "transaction_status"):
        return current
    return None


def _table(connection: object, name: str) -> bool:
    row = _one(connection, "SELECT to_regclass(%s)", (name,))
    _rollback(connection)
    return bool(row and row[0])


def _one(connection: object, query: str, params: tuple[str, ...] | None = None) -> tuple[object, ...] | None:
    cursor = connection.cursor()  # type: ignore[attr-defined]
    try:
        cursor.execute(query, params)
        row = cursor.fetchone()
    finally:
        cursor.close()
    return row if isinstance(row, tuple) else None


def _payload(value: object) -> Mapping[str, object] | None:
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except json.JSONDecodeError:
            return None
    if isinstance(value, Mapping):
        return value
    return None


def _rollback(connection: object) -> None:
    rollback = getattr(connection, "rollback", None)
    if callable(rollback):
        rollback()


def _emit(payload: dict[str, object]) -> None:
    _LOG.info("%s", json.dumps(payload, ensure_ascii=True, sort_keys=True, separators=(",", ":")))


_ENV_DECISION = frozenset({"accepted", "refused", "unchanged"})
_ENV_REASON = frozenset(
    {"promotion", "promotion_incomplete", "rollback", "unchanged", "forbidden", "unknown"}
)


def write_environment(
    *,
    repository: str,
    decision: str,
    reason: str,
    environment: str,
    read_at: datetime,
) -> None:
    """Une décision d'environnement : identifiants et codes, rien d'autre."""
    if decision not in _ENV_DECISION or reason not in _ENV_REASON:
        return
    payload: dict[str, object] = {
        "kind": "environment",
        "ts": _stamp(read_at),
        "repository": _repository(repository),
        "decision": decision,
        "reason": reason,
    }
    if environment in {"staging", "prod"}:
        payload["environment"] = environment
    _emit(payload)


_EVENT_CODE = re.compile(r"^[a-z_]{1,32}$")
_EVENT_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.:-]{0,79}$")


def write_events(
    rows: tuple[tuple[str, str, str, int, int, str], ...], *, repository: str, read_at: datetime,
) -> None:
    stamp = _stamp(read_at)
    repo = _repository(repository)
    for decision, reason, event, issue, pull, sha in rows:
        if _EVENT_CODE.fullmatch(decision) is None or _EVENT_CODE.fullmatch(reason) is None:
            continue
        payload: dict[str, object] = {
            "kind": "event", "ts": stamp, "repository": repo, "decision": decision, "reason": reason,
        }
        if _EVENT_ID.fullmatch(event) is not None and "://" not in event:
            payload["event"] = event
        if type(issue) is int and issue > 0:
            payload["issue"] = issue
        if type(pull) is int and pull > 0:
            payload["pull"] = pull
        if len(sha) == 40 and all(char in "0123456789abcdef" for char in sha):
            payload["sha"] = sha
        _emit(payload)


_AXEL_PHASE = frozenset({"start", "end"})
_RETOUR_KIND = frozenset({"revert", "rollback", "reopen"})


def _mission_ref(issue: int, mission: str) -> dict[str, object] | None:
    """Référence issue/mission opaque. Absent si aucune n'est utilisable."""
    fields: dict[str, object] = {}
    if type(issue) is int and issue > 0:
        fields["issue"] = issue
    if (
        isinstance(mission, str)
        and mission.strip()
        and "://" not in mission
        and "@" not in mission
        and " " not in mission
    ):
        fields["mission"] = mission.strip()
    if not fields:
        return None
    return fields


def _write_measure(
    *,
    kind: str,
    decision: str,
    reason: str,
    event_id: str,
    repository: str,
    read_at: datetime,
    issue: int = 0,
    mission: str = "",
    pull: int = 0,
    sha: str = "",
    connection: object | None = None,
) -> Mapping[str, object] | None:
    """Construit, émet et persiste une ligne de mesure L4."""
    if _EVENT_ID.fullmatch(event_id) is None:
        return None
    ref = _mission_ref(issue, mission)
    if ref is None:
        return None
    payload: dict[str, object] = {
        "kind": kind,
        "ts": _stamp(read_at),
        "repository": _repository(repository),
        "decision": decision,
        "reason": reason,
        "event": event_id,
    }
    payload.update(ref)
    if type(pull) is int and pull > 0:
        payload["pull"] = pull
    if len(sha) == 40 and all(char in "0123456789abcdef" for char in sha):
        payload["sha"] = sha
    _emit(payload)
    target = _persistable(connection)
    if target is not None:
        store_payload(target, payload)
    return payload


def write_axel_solicitation(
    *,
    phase: str,
    event_id: str,
    repository: str,
    read_at: datetime,
    issue: int = 0,
    mission: str = "",
    connection: object | None = None,
) -> Mapping[str, object] | None:
    """Point d'entrée explicite : début/fin de sollicitation Axel.

    Pas d'estimation. L'appelant trace une sollicitation réelle. ``read_at``
    est injecté (horloge de test ou horodatage source).
    """
    if phase not in _AXEL_PHASE:
        return None
    return _write_measure(
        kind="axel",
        decision=phase,
        reason="solicitation",
        event_id=event_id,
        repository=repository,
        read_at=read_at,
        issue=issue,
        mission=mission,
        connection=connection,
    )


def write_retour_arriere(
    *,
    kind: str,
    event_id: str,
    repository: str,
    read_at: datetime,
    issue: int = 0,
    mission: str = "",
    pull: int = 0,
    sha: str = "",
    connection: object | None = None,
) -> Mapping[str, object] | None:
    """Enregistre un revert, rollback ou reopen de mission (mesure L4)."""
    if kind not in _RETOUR_KIND:
        return None
    return _write_measure(
        kind="retour",
        decision=kind,
        reason="mesure",
        event_id=event_id,
        repository=repository,
        read_at=read_at,
        issue=issue,
        mission=mission,
        pull=pull,
        sha=sha,
        connection=connection,
    )

def store_payload(connection: object, payload: Mapping[str, object]) -> None:
    """Insère un payload JSONB si la table existe. Pas de CREATE (JSONB 0011)."""
    try:
        if not _table(connection, "cycle_journal"):
            return
        from brain_core.persistence.connection import transaction

        with transaction(connection):  # type: ignore[arg-type]
            cursor = connection.cursor()  # type: ignore[attr-defined]
            try:
                cursor.execute(
                    "INSERT INTO cycle_journal (payload) VALUES (%s::jsonb)",
                    (json.dumps(payload, ensure_ascii=True, sort_keys=True),),
                )
            finally:
                cursor.close()
    except Exception:
        _rollback(connection)


def read_payloads(connection: object) -> tuple[Mapping[str, object], ...]:
    """Tous les payloads ``cycle_journal`` par ``id``. Aucune écriture."""
    if not _table(connection, "cycle_journal"):
        return ()
    cursor = connection.cursor()  # type: ignore[attr-defined]
    try:
        cursor.execute("SELECT payload FROM cycle_journal ORDER BY id ASC")
        rows = cursor.fetchall()
    finally:
        cursor.close()
    _rollback(connection)
    found: list[Mapping[str, object]] = []
    for row in rows:
        if not isinstance(row, tuple) or not row:
            continue
        payload = _payload(row[0])
        if payload is not None:
            found.append(payload)
    return tuple(found)
