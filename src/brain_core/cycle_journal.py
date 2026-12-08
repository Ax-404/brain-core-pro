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
_LAST_SUMMARY: dict[str, object] | None = None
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


def last_summary() -> Mapping[str, object] | None:
    """Dernière synthèse émise, ou rien. Lecture seule pour la promotion."""
    return None if _LAST_SUMMARY is None else dict(_LAST_SUMMARY)


def reset_last_summary() -> None:
    """Efface la synthèse retenue. Réservé aux essais."""
    global _LAST_SUMMARY
    _LAST_SUMMARY = None


def write_cycle(
    *,
    repository: str,
    cycle: CycleReading,
    tick: TickResult | None,
    notes: tuple[GuardNote, ...],
    closed: Mapping[int, str] | None = None,
    statuses: tuple[StatusDecision, ...] = (),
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
    _remember_summary(summary)
    _emit(summary)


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


def _remember_summary(payload: dict[str, object]) -> None:
    global _LAST_SUMMARY
    _LAST_SUMMARY = dict(payload)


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
