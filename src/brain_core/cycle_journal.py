"""Une ligne JSON par issue évaluée, puis la synthèse du cycle.

Les décisions de lancement ne sont pas recalculées ici. Les motifs du
garde-fou sont traduits en codes stables. Ni titre, ni corps, ni adresse.
"""

from __future__ import annotations

import json
import logging
from datetime import datetime, timezone
from uuid import uuid4

from brain_core.contracts.mission import MissionStatus
from brain_core.garde import GuardNote
from brain_core.lecture.reader import CycleReading, QualifiedIssue
from brain_core.orchestrateur.tick import TickResult

_LOG = logging.getLogger("brain_core.cycle_journal")
_REASON = {
    "delai_non_ecoule": "min_interval",
    "plafond_journalier": "daily_cap",
    "sans_base": "no_database",
    "sans_evenement_humain": "no_human_event",
    "premier": "first_launch",
    "evenement_humain": "human_event",
}


def write_cycle(
    *,
    repository: str,
    cycle: CycleReading,
    tick: TickResult | None,
    notes: tuple[GuardNote, ...],
) -> None:
    """Écrit les lignes du cycle déjà décidé."""
    cycle_id = uuid4().hex
    stamp = _stamp(cycle.read_at)
    repo = _repository(repository)
    entries = _entries(cycle, tick, notes)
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
    _emit(
        {
            "kind": "summary",
            "ts": stamp,
            "cycle": cycle_id,
            "repository": repo,
            "seen": len(entries),
            "launched": _count(entries, "launch"),
            "refused": _count(entries, "refuse"),
            "waiting": _count(entries, "wait"),
        }
    )


def _entries(
    cycle: CycleReading,
    tick: TickResult | None,
    notes: tuple[GuardNote, ...],
) -> tuple[tuple[int, str, str, int, datetime | None], ...]:
    by_number = {note.issue_number: note for note in notes}
    daily = max((note.launches_today for note in notes), default=0)
    rows: list[tuple[int, str, str, int, datetime | None]] = []
    ordered = sorted(cycle.qualified, key=lambda item: item.ref.number)
    for item in ordered:
        note = by_number.get(item.ref.number)
        if note is not None:
            rows.append((item.ref.number, *_from_note(note)))
            continue
        rows.append((item.ref.number, *_without_note(item, cycle, tick, notes, daily)))
    return tuple(rows)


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


def _emit(payload: dict[str, object]) -> None:
    _LOG.info("%s", json.dumps(payload, ensure_ascii=True, sort_keys=True, separators=(",", ":")))
