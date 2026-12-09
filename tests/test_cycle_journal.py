"""Journal de cycle, hors réseau. Le dépôt d'exemple reste example.invalid."""

from __future__ import annotations

import json
import unittest
from datetime import datetime, timedelta, timezone

from brain_core.commande import run
from brain_core.contracts import (
    DEFAULT_AUTHORIZED_AUTHOR,
    MISSION_GO_LABEL,
    PROPOSITION_LABEL,
    STOP_LABEL,
)
from brain_core.cycle_journal import write_cycle
from brain_core.forge.ports import ForgeError, ForgeIssue
from brain_core.garde import (
    ClosedGuard,
    GuardClaim,
    GuardConfig,
    GuardDecision,
    GuardRecord,
    IssueView,
    observe,
)
from brain_core.lecture import read_once
from brain_core.persistence import SwappableConnection


REPO = "exemple/projet"
WHEN = datetime(2026, 1, 1, tzinfo=timezone.utc)
TITLE = "TITRE-NE-DOIT-PAS-FUIR"
URL = "https://example.invalid/secret-chemin"
_FICHE = (
    "### CRITÈRES D'ACCEPTATION\nun critère\n"
    "### FICHIERS CONCERNÉS\npaquet/exemple.py\n"
    "### HORS PÉRIMÈTRE\nhors de ce lot\n"
    "### TESTS ATTENDUS\npytest du lot"
)
BODY = (
    "### OBJECTIF\nvoir "
    + URL
    + " jeton-factice\n### FINI QUAND\ntermine\n### JAMAIS\nrien\n"
    + _FICHE
)


class _Clock:
    def __call__(self) -> datetime:
        return WHEN


class _Forge:
    def __init__(self, rounds: list[list[ForgeIssue]]) -> None:
        self._rounds = rounds
        self._index = 0
        self._current: list[ForgeIssue] = []

    def list_issues(self, *, state: str = "open", labels: object = None) -> list[ForgeIssue]:
        del labels
        self._current = self._rounds[self._index]
        self._index += 1
        return [issue for issue in self._current if issue.state == state]

    def get_issue(self, number: int) -> ForgeIssue:
        for issue in self._current:
            if issue.number == number:
                return issue
        raise ForgeError("absente")


class _Cursor:
    def __init__(self, store: _Store) -> None:
        self._store = store
        self._rows: list[tuple[object, ...]] = []

    def execute(self, query: str, params: object = None) -> None:
        if "INSERT INTO launch_guard" in query and isinstance(params, tuple):
            self._store.add(params)
            self._rows = []
            return
        if "FROM launch_guard" in query and isinstance(params, tuple):
            self._rows = self._store.match(params)
            return
        self._rows = []

    def fetchone(self) -> tuple[object, ...] | None:
        return self._rows[0] if self._rows else None

    def fetchall(self) -> list[tuple[object, ...]]:
        return list(self._rows)

    def close(self) -> None:
        return None


class _Store:
    def __init__(self) -> None:
        self.rows: list[tuple[object, ...]] = []

    def cursor(self) -> _Cursor:
        return _Cursor(self)

    def commit(self) -> None:
        return None

    def rollback(self) -> None:
        return None

    def close(self) -> None:
        return None

    def add(self, params: tuple[object, ...]) -> None:
        self.rows.append(params)

    def match(self, params: tuple[object, ...]) -> list[tuple[object, ...]]:
        repository, number, attempt, start, end = params
        found: list[tuple[object, ...]] = []
        for row in self.rows:
            recorded = row[4]
            if not isinstance(recorded, datetime):
                continue
            same_issue = row[1] == number
            same_attempt = row[10] == attempt
            launched_today = row[2] == "launched" and start <= recorded < end
            if row[0] == repository and (same_issue or same_attempt or launched_today):
                found.append(_select_row(row))
        found.sort(key=lambda item: item[3] if isinstance(item[3], datetime) else WHEN, reverse=True)
        return found


class _JournalRow:
    def __init__(self, conn: _JournalConn) -> None:
        self._conn = conn
        self._found: tuple[object, ...] | None = None

    def execute(self, query: str, params: object = None) -> None:
        if "to_regclass" in query:
            self._found = ("cycle_journal",)
            return
        if query.startswith("INSERT") and "cycle_journal" in query and isinstance(params, tuple):
            self._conn.payloads.append(json.loads(str(params[0])))
            self._found = None
            return
        self._found = None

    def fetchone(self) -> tuple[object, ...] | None:
        return self._found

    def fetchall(self) -> list[tuple[object, ...]]:
        return []

    def close(self) -> None:
        return None


class _JournalConn:
    def __init__(self) -> None:
        self.payloads: list[dict[str, object]] = []
        self.transaction_status = "I"

    def cursor(self) -> _JournalRow:
        return _JournalRow(self)

    def commit(self) -> None:
        return None

    def rollback(self) -> None:
        return None

    def close(self) -> None:
        return None


def _select_row(row: tuple[object, ...]) -> tuple[object, ...]:
    return (row[1], row[2], row[3], row[4], row[5], row[6], row[7], row[8], row[9], row[10])


def _issue(number: int, labels: tuple[str, ...]) -> ForgeIssue:
    return ForgeIssue(
        number=number,
        title=TITLE,
        body=BODY,
        author=DEFAULT_AUTHORIZED_AUTHOR,
        state="open",
        labels=labels,
    )


def _view() -> IssueView:
    return IssueView(title="ancien", body="ancien", state="open", labels=())


def _record(number: int, recorded_at: datetime) -> GuardRecord:
    return GuardRecord(
        repository=REPO,
        issue_number=number,
        outcome="launched",
        reason="premier",
        recorded_at=recorded_at,
        view=_view(),
        attempt="seed",
    )


def _lines(captured: object) -> list[dict[str, object]]:
    output = getattr(captured, "output")
    return [json.loads(line[line.index("{") :]) for line in output]


class TestCycleJournalFormat(unittest.TestCase):
    def test_guard_reasons_keep_their_counters(self) -> None:
        early = _record(3, WHEN)
        later = GuardClaim(
            repository=REPO,
            issue_number=3,
            view=_view(),
            now=WHEN + timedelta(seconds=10),
            attempt="nouveau",
        )
        delay = observe(
            (early,),
            later,
            GuardConfig(),
            GuardDecision(outcome="refused", reason="delai_non_ecoule", issue_number=3),
            inserted=True,
        )
        self.assertEqual(delay.launches_today, 1)
        self.assertEqual(delay.next_launch_at, WHEN + timedelta(seconds=21600))
        cap = observe(
            (_record(1, WHEN), _record(2, WHEN), _record(3, WHEN)),
            GuardClaim(
                repository=REPO,
                issue_number=4,
                view=_view(),
                now=WHEN + timedelta(hours=1),
                attempt="plafond",
            ),
            GuardConfig(),
            GuardDecision(outcome="stopped", reason="plafond_journalier", issue_number=4),
            inserted=True,
        )
        self.assertEqual(cap.launches_today, 3)
        self.assertEqual(cap.next_launch_at, WHEN + timedelta(days=1))
        closed = ClosedGuard()
        closed.claim(repository=REPO, issue_number=5, view=_view(), now=WHEN, attempt="sans")
        cycle = read_once(_Forge([[_issue(4, (MISSION_GO_LABEL,))]]), repository=REPO, clock=_Clock())
        with self.assertLogs("brain_core.cycle_journal", level="INFO") as captured:
            write_cycle(repository=REPO, cycle=cycle, tick=None, notes=(cap, closed.take_notes()[0]))
        rows = _lines(captured)
        by_issue = {row["issue"]: row for row in rows if row["kind"] == "issue"}
        self.assertEqual(by_issue[4]["decision"], "refuse")
        self.assertEqual(by_issue[4]["reason"], "daily_cap")
        self.assertEqual(by_issue[4]["launches_today"], 3)
        self.assertEqual(by_issue[4]["next_launch_at"], "2026-01-02T00:00:00Z")
        self.assertEqual(rows[-1]["kind"], "summary")
        self.assertEqual(rows[-1]["seen"], 1)

    def test_title_and_url_do_not_leak(self) -> None:
        cycle = read_once(_Forge([[_issue(3, (MISSION_GO_LABEL,))]]), repository=REPO, clock=_Clock())
        note = observe(
            (_record(3, WHEN),),
            GuardClaim(
                repository=REPO,
                issue_number=3,
                view=_view(),
                now=WHEN + timedelta(seconds=10),
                attempt="fuite",
            ),
            GuardConfig(),
            GuardDecision(outcome="refused", reason="delai_non_ecoule", issue_number=3),
            inserted=True,
        )
        with self.assertLogs("brain_core.cycle_journal", level="INFO") as captured:
            write_cycle(repository=URL, cycle=cycle, tick=None, notes=(note,))
        text = "\n".join(captured.output)
        self.assertNotIn(TITLE, text)
        self.assertNotIn(URL, text)
        self.assertNotIn("jeton-factice", text)
        raw = captured.output[0]
        row = json.loads(raw[raw.index("{") :])
        self.assertEqual(row["repository"], "")
        self.assertEqual(row["reason"], "min_interval")
        self.assertEqual(row["decision"], "refuse")
        self.assertEqual(row["next_launch_at"], "2026-01-01T06:00:00Z")
        self.assertEqual(row["launches_today"], 1)

    def test_swappable_persists_via_underlying_connection(self) -> None:
        cycle = read_once(_Forge([[_issue(4, (MISSION_GO_LABEL,))]]), repository=REPO, clock=_Clock())
        inner = _JournalConn()
        wrapped = SwappableConnection(inner)
        plain = _Store()
        with self.assertLogs("brain_core.cycle_journal", level="INFO"):
            write_cycle(repository=REPO, cycle=cycle, tick=None, notes=(), connection=wrapped)
            write_cycle(repository=REPO, cycle=cycle, tick=None, notes=(), connection=plain)
        self.assertEqual(len(inner.payloads), 1)
        self.assertEqual(inner.payloads[0]["kind"], "summary")
        self.assertIs(wrapped.underlying(), inner)


class TestCycleWithFakeClient(unittest.TestCase):
    def test_one_cycle_covers_launch_refuse_and_wait(self) -> None:
        store = _Store()
        store.add(
            (
                REPO,
                2,
                "launched",
                "premier",
                WHEN - timedelta(days=2),
                "open",
                "ancien",
                "ancien",
                "[]",
                None,
                "seed",
            )
        )
        forge = _Forge(
            [
                [
                    _issue(2, (MISSION_GO_LABEL,)),
                    _issue(4, (PROPOSITION_LABEL,)),
                    _issue(8, (MISSION_GO_LABEL,)),
                    _issue(9, (MISSION_GO_LABEL,)),
                ],
                [_issue(1, (STOP_LABEL,))],
            ]
        )
        with self.assertLogs("brain_core.cycle_journal", level="INFO") as captured:
            result = run(
                forge,
                repository=REPO,
                sleep=lambda _duration: None,
                clock=_Clock(),
                connection=store,
            )
        self.assertIs(result.ticks[0].phase.value, "authorization")
        self.assertEqual(result.ticks[0].active.issue.number, 8)
        self.assertIsNone(result.ticks[0].execution)
        text = "\n".join(captured.output)
        self.assertNotIn(TITLE, text)
        self.assertNotIn(URL, text)
        self.assertNotIn("jeton-factice", text)
        rows = [row for row in _lines(captured) if "cycle" in row]
        first = rows[0]["cycle"]
        issues = [row for row in rows if row["cycle"] == first and row["kind"] == "issue"]
        summary = next(row for row in rows if row["cycle"] == first and row["kind"] == "summary")
        self.assertEqual(
            [(row["issue"], row["decision"], row["reason"]) for row in issues],
            [
                (2, "refuse", "no_human_event"),
                (4, "wait", "policy"),
                (8, "launch", "first_launch"),
                (9, "wait", "already_running"),
            ],
        )
        self.assertEqual(issues[2]["launches_today"], 1)
        self.assertEqual(issues[2]["next_launch_at"], "2026-01-01T06:00:00Z")
        self.assertIsNone(issues[0]["next_launch_at"])
        self.assertEqual(summary["seen"], 4)
        self.assertEqual(summary["launched"], 1)
        self.assertEqual(summary["refused"], 1)
        self.assertEqual(summary["waiting"], 2)

    def test_without_a_database_the_lines_say_no_database(self) -> None:
        forge = _Forge(
            [
                [
                    _issue(2, (MISSION_GO_LABEL,)),
                    _issue(4, (PROPOSITION_LABEL,)),
                    _issue(8, (MISSION_GO_LABEL,)),
                ],
                [_issue(1, (STOP_LABEL,))],
            ]
        )
        with self.assertLogs("brain_core.cycle_journal", level="INFO") as captured:
            result = run(
                forge,
                repository=REPO,
                sleep=lambda _duration: None,
                clock=_Clock(),
            )
        self.assertIsNone(result.ticks[0].phase)
        self.assertIsNone(result.ticks[0].active)
        rows = [row for row in _lines(captured) if "cycle" in row]
        first = rows[0]["cycle"]
        issues = [row for row in rows if row["cycle"] == first and row["kind"] == "issue"]
        self.assertEqual(
            [(row["issue"], row["decision"], row["reason"]) for row in issues],
            [
                (2, "refuse", "no_database"),
                (4, "wait", "policy"),
                (8, "refuse", "no_database"),
            ],
        )
        self.assertEqual(issues[0]["launches_today"], 0)
        self.assertIsNone(issues[0]["next_launch_at"])
