"""Garde-fou de relance, hors réseau."""

from __future__ import annotations

import threading
import unittest
from collections.abc import Sequence
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

from brain_core.contracts import (
    DEFAULT_AUTHORIZED_AUTHOR,
    MISSION_GO_LABEL,
    STOP_LABEL,
    ExecutionStatus,
)
from brain_core.forge.ports import ForgeIssue
from brain_core.forge.github import GitHubForge
from brain_core.forge.ports import actor_facts
from brain_core.garde import (
    CAP_ENV,
    DEFAULT_DAILY_CAP,
    DEFAULT_MIN_INTERVAL_SECONDS,
    MIN_ENV,
    SERVICE_ACTOR,
    GuardConfig,
    GuardConfigError,
    IssueView,
    MemoryGuard,
    config_from_env,
    human_event,
)
from brain_core.harnais.brief import ControleFiche, controler_fiche
from brain_core.commande import run
from brain_core.lecture import InvalidLectureError
from brain_core.orchestrateur import Orchestrateur
from brain_core.persistence.launch_guard import PostgresLaunchGuard


REPO = "example.invalid/org/projet"
WHEN = datetime(2026, 12, 3, 12, 0, tzinfo=timezone.utc)
_FICHE = (
    "### CRITÈRES D'ACCEPTATION\nun critère\n"
    "### FICHIERS CONCERNÉS\npaquet/exemple.py\n"
    "### HORS PÉRIMÈTRE\nhors de ce lot\n"
    "### TESTS ATTENDUS\npytest du lot"
)
BODY = "### OBJECTIF\ncorps-secret\n### FINI QUAND\ntermine\n### JAMAIS\nrien\n" + _FICHE


def _view(
    title: str = "Titre",
    *,
    updated_at: datetime | None = None,
    state: str = "open",
    actors: tuple[tuple[str, datetime], ...] = (),
) -> IssueView:
    return IssueView(
        title=title,
        body=BODY,
        state=state,
        labels=(MISSION_GO_LABEL,),
        updated_at=updated_at,
        actors=actors,
    )


def _ask(guard: object, attempt: str, *, number: int = 2, view: IssueView | None = None, now: datetime = WHEN):
    claim = getattr(guard, "claim")
    return claim(
        repository=REPO,
        issue_number=number,
        view=_view() if view is None else view,
        now=now,
        attempt=attempt,
    )


def _issue(number: int) -> ForgeIssue:
    return ForgeIssue(
        number=number,
        title="Titre",
        body=BODY,
        author=DEFAULT_AUTHORIZED_AUTHOR,
        state="open",
        labels=(MISSION_GO_LABEL,),
    )


class MemoryForge:
    def __init__(self, issues: Sequence[ForgeIssue]) -> None:
        self.issues = list(issues)

    def list_issues(
        self,
        *,
        state: str = "open",
        labels: Sequence[str] | None = None,
    ) -> list[ForgeIssue]:
        del state, labels
        return list(self.issues)

    def get_issue(self, number: int) -> ForgeIssue:
        for issue in self.issues:
            if issue.number == number:
                return issue
        raise AssertionError(number)


class RecordingAdapter:
    def __init__(self) -> None:
        self.calls = 0

    def execute(self, request: object) -> object:
        del request
        self.calls += 1
        from brain_core.contracts import ExecutionResult, IssueRef

        return ExecutionResult(
            issue=IssueRef(repository=REPO, number=2),
            status=ExecutionStatus.SUCCEEDED,
            executed=True,
            summary="Exécution enregistrée.",
        )


class FixedClock:
    def __call__(self) -> datetime:
        return WHEN


class _Cursor:
    def __init__(self, conn: _Connection) -> None:
        self._conn = conn
        self._rows: list[tuple[object, ...]] = []

    def execute(self, query: str, params: object = None) -> None:
        self._conn.queries.append((query, params))
        if self._conn.queued:
            self._rows = self._conn.queued.pop(0)
        else:
            self._rows = []

    def fetchone(self) -> tuple[object, ...] | None:
        return self._rows[0] if self._rows else None

    def fetchall(self) -> list[tuple[object, ...]]:
        return list(self._rows)

    def close(self) -> None:
        return None


class _Connection:
    def __init__(self, queued: list[list[tuple[object, ...]]]) -> None:
        self.queued = queued
        self.queries: list[tuple[str, object]] = []
        self.commits = 0

    def cursor(self) -> _Cursor:
        return _Cursor(self)

    def commit(self) -> None:
        self.commits += 1

    def rollback(self) -> None:
        return None

    def close(self) -> None:
        return None


class _Gate:
    def __init__(self) -> None:
        self.rows: list[tuple[object, ...]] = []
        self.cv = threading.Condition()
        self.busy = False
        self.overlap = 0
        self.peak = 0


class _GateCursor:
    def __init__(self, gate: _Gate) -> None:
        self._gate = gate
        self._rows: list[tuple[object, ...]] = []

    def execute(self, query: str, params: object = None) -> None:
        if "pg_advisory_xact_lock" in query:
            with self._gate.cv:
                while self._gate.busy:
                    self._gate.cv.wait()
                self._gate.busy = True
                self._gate.overlap += 1
                self._gate.peak = max(self._gate.peak, self._gate.overlap)
            self._rows = []
            return
        if isinstance(params, tuple) and "INSERT INTO launch_guard" in query:
            self._gate.rows.append(tuple(params[1:11]))
            self._rows = []
            return
        rows = list(self._gate.rows)
        if "ORDER BY recorded_at DESC" in query:
            rows.sort(key=_recorded_at, reverse=True)
        self._rows = rows

    def fetchone(self) -> tuple[object, ...] | None:
        return self._rows[0] if self._rows else None

    def fetchall(self) -> list[tuple[object, ...]]:
        return list(self._rows)

    def close(self) -> None:
        return None


class _GateConnection:
    def __init__(self, gate: _Gate) -> None:
        self._gate = gate

    def cursor(self) -> _GateCursor:
        return _GateCursor(self._gate)

    def commit(self) -> None:
        with self._gate.cv:
            self._gate.overlap = max(0, self._gate.overlap - 1)
            self._gate.busy = False
            self._gate.cv.notify_all()

    def rollback(self) -> None:
        self.commit()

    def close(self) -> None:
        return None


def _recorded_at(item: tuple[object, ...]) -> datetime:
    moment = item[3]
    if isinstance(moment, datetime):
        return moment
    raise AssertionError("horodatage")


class TestGuardRules(unittest.TestCase):
    def test_absent_values_use_the_prudent_defaults(self) -> None:
        config = config_from_env({})
        blank = config_from_env({MIN_ENV: "  ", CAP_ENV: ""})
        explicit = config_from_env({MIN_ENV: "10", CAP_ENV: "4"})
        self.assertEqual(config.min_interval_seconds, DEFAULT_MIN_INTERVAL_SECONDS)
        self.assertEqual(config.daily_cap, DEFAULT_DAILY_CAP)
        self.assertEqual(blank.min_interval_seconds, 21600)
        self.assertEqual(blank.daily_cap, 3)
        self.assertEqual(explicit.min_interval_seconds, 10)
        self.assertEqual(explicit.daily_cap, 4)
        self.assertEqual(DEFAULT_MIN_INTERVAL_SECONDS, 21600)
        self.assertEqual(DEFAULT_DAILY_CAP, 3)

    def test_invalid_guard_stops_before_any_read(self) -> None:
        class _Boom:
            def list_issues(
                self,
                *,
                state: str = "open",
                labels: Sequence[str] | None = None,
            ) -> list[ForgeIssue]:
                del state, labels
                raise AssertionError("lecture")

            def get_issue(self, number: int) -> ForgeIssue:
                del number
                raise AssertionError("lecture")

        with self.assertRaises(InvalidLectureError):
            run(
                _Boom(),
                repository=REPO,
                clock=FixedClock(),
                sleep=lambda _duration: None,
                environ={MIN_ENV: "0"},
            )

    def test_zero_negative_and_unlimited_are_refused(self) -> None:
        for raw in ("0", "-1", "illimité", "unlimited", "inf"):
            with self.assertRaises(GuardConfigError):
                config_from_env({MIN_ENV: raw})
            with self.assertRaises(GuardConfigError):
                config_from_env({CAP_ENV: raw})

    def test_open_issue_without_a_human_event_launches_once(self) -> None:
        guard = MemoryGuard()
        forge = MemoryForge([_issue(2)])
        first_adapter = RecordingAdapter()
        first = Orchestrateur(
            repository=REPO,
            forge=forge,
            adapter=first_adapter,
            clock=FixedClock(),
        )
        first.use_launch_guard(guard.claim)
        for _ in range(4):
            first.tick()
        self.assertEqual(first_adapter.calls, 1)
        self.assertIsNone(first.active_mission)
        second_adapter = RecordingAdapter()
        second = Orchestrateur(
            repository=REPO,
            forge=forge,
            adapter=second_adapter,
            clock=FixedClock(),
        )
        second.use_launch_guard(guard.claim)
        again = second.tick()
        self.assertIsNone(again.execution)
        self.assertIsNone(second.active_mission)
        self.assertEqual(second_adapter.calls, 0)
        launched = [item for item in guard.records if item.outcome == "launched"]
        refused = [item for item in guard.records if item.reason == "sans_evenement_humain"]
        self.assertEqual(len(launched), 1)
        self.assertEqual(len(refused), 1)

    def test_delay_not_elapsed_is_a_refusal(self) -> None:
        guard = MemoryGuard()
        _ask(guard, "1", view=_view(updated_at=WHEN))
        nudged = _view(title="Titre revu", updated_at=WHEN + timedelta(seconds=1))
        untouched = _ask(guard, "2", view=nudged, now=WHEN + timedelta(seconds=10))
        self.assertEqual(untouched.reason, "sans_evenement_humain")
        human = _view(actors=((DEFAULT_AUTHORIZED_AUTHOR, WHEN + timedelta(seconds=1)),))
        service = _view(actors=((SERVICE_ACTOR, WHEN + timedelta(seconds=1)),))
        self.assertFalse(human_event(nudged, launched_at=WHEN))
        self.assertFalse(human_event(service, launched_at=WHEN))
        self.assertTrue(human_event(human, launched_at=WHEN))
        delayed = _ask(guard, "3", view=human, now=WHEN + timedelta(seconds=10))
        self.assertEqual(delayed.outcome, "refused")
        self.assertEqual(delayed.reason, "delai_non_ecoule")

    def test_daily_cap_stops_and_is_traced(self) -> None:
        guard = MemoryGuard(GuardConfig(daily_cap=3))
        for number in (1, 2, 3):
            decision = _ask(guard, f"n{number}", number=number)
            self.assertEqual(decision.outcome, "launched")
        stopped = _ask(guard, "n4", number=4)
        self.assertEqual(stopped.outcome, "stopped")
        self.assertEqual(stopped.reason, "plafond_journalier")
        self.assertEqual(
            [item.outcome for item in guard.records if item.issue_number == 4],
            ["stopped"],
        )

    def test_restart_keeps_the_counter(self) -> None:
        config = GuardConfig()
        first = MemoryGuard(config)
        _ask(first, "1")
        restarted = MemoryGuard(config, records=first.records)
        decision = _ask(restarted, "2", now=WHEN + timedelta(hours=7))
        self.assertEqual(decision.outcome, "refused")
        self.assertEqual(
            sum(1 for item in restarted.records if item.outcome == "launched"),
            1,
        )

    def test_the_same_attempt_does_not_launch_twice(self) -> None:
        guard = MemoryGuard()
        kwargs = {
            "repository": REPO,
            "issue_number": 2,
            "view": _view(),
            "now": WHEN,
            "attempt": "meme-essai",
        }
        first = guard.claim(**kwargs)
        second = guard.claim(**kwargs)
        self.assertEqual(first.outcome, "launched")
        self.assertEqual(second.outcome, "launched")
        self.assertEqual(
            sum(1 for item in guard.records if item.outcome == "launched"),
            1,
        )

    def test_two_concurrent_claims_launch_once(self) -> None:
        guard = MemoryGuard()
        barrier = threading.Barrier(2)
        found: list[str] = []
        gate = threading.Lock()

        def worker(attempt: str) -> None:
            barrier.wait()
            decision = _ask(guard, attempt, number=8)
            with gate:
                found.append(decision.outcome)

        threads = [
            threading.Thread(target=worker, args=("fil-1",)),
            threading.Thread(target=worker, args=("fil-2",)),
        ]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        self.assertEqual(found.count("launched"), 1)
        self.assertEqual(
            sum(1 for item in guard.records if item.outcome == "launched"),
            1,
        )

    def test_decision_log_omits_the_issue_body(self) -> None:
        guard = MemoryGuard()
        with self.assertLogs("brain_core.garde", level="INFO") as captured:
            _ask(guard, "journal")
        text = "\n".join(captured.output)
        self.assertIn("event=decision", text)
        self.assertIn("outcome=launched", text)
        self.assertIn("issue=2", text)
        self.assertNotIn(BODY, text)
        self.assertNotIn("jeton", text)

    def test_restart_reads_the_stored_launch(self) -> None:
        row = (
            2,
            "launched",
            "premier",
            WHEN,
            "open",
            "Titre",
            BODY,
            [MISSION_GO_LABEL],
            None,
            "1:2",
        )
        connection = _Connection([[], [row]])
        guard = PostgresLaunchGuard(connection, GuardConfig())
        decision = _ask(guard, "2:2", now=WHEN + timedelta(hours=7))
        self.assertEqual(decision.outcome, "refused")
        self.assertEqual(decision.reason, "sans_evenement_humain")
        inserted = [params for query, params in connection.queries if "INSERT INTO launch_guard" in query]
        self.assertEqual(len(inserted), 1)
        self.assertEqual(inserted[0][2], "refused")
        self.assertNotIn(BODY, " ".join(query for query, _params in connection.queries if "event=" in query))

    def test_an_old_row_reopens_neither_event_nor_delay(self) -> None:
        newer = (
            2, "launched", "premier", WHEN, "open", "Titre", BODY, [MISSION_GO_LABEL], None, "recent",
        )
        older = (
            2, "launched", "premier", WHEN - timedelta(days=2), "open", "Ancien", BODY,
            [MISSION_GO_LABEL], None, "ancien",
        )
        delayed = _Connection([[], [newer, older]])
        delay = _ask(
            PostgresLaunchGuard(delayed, GuardConfig()),
            "delai",
            view=_view(actors=((DEFAULT_AUTHORIZED_AUTHOR, WHEN + timedelta(seconds=1)),)),
            now=WHEN + timedelta(seconds=10),
        )
        self.assertEqual(delay.reason, "delai_non_ecoule")
        self.assertIn("ORDER BY recorded_at DESC", delayed.queries[1][0])
        event = _Connection([[], [newer, older]])
        missed = _ask(
            PostgresLaunchGuard(event, GuardConfig()),
            "evt",
            view=_view(actors=((DEFAULT_AUTHORIZED_AUTHOR, WHEN - timedelta(hours=1)),)),
            now=WHEN + timedelta(seconds=10),
        )
        self.assertEqual(missed.reason, "sans_evenement_humain")

    def test_github_payload_names_the_actor_without_using_updated_at(self) -> None:
        created = "2026-12-03T08:00:00Z"
        payload = {
            "number": 26,
            "title": "T",
            "body": "",
            "state": "open",
            "user": {"login": DEFAULT_AUTHORIZED_AUTHOR},
            "created_at": created,
            "updated_at": "2026-12-03T12:00:00Z",
            "closed_by": {"login": DEFAULT_AUTHORIZED_AUTHOR},
            "closed_at": "2026-12-03T11:40:00Z",
            "comments": [
                {"user": {"login": SERVICE_ACTOR}, "created_at": "2026-12-03T11:00:00Z"},
                {"user": {"login": DEFAULT_AUTHORIZED_AUTHOR}, "created_at": "2026-12-03T11:30:00Z"},
            ],
        }
        def transport(request: object) -> object:
            path = getattr(request, "path", "")
            if isinstance(path, str) and path.endswith("/timeline"):
                return []
            return payload

        issue = GitHubForge(
            owner="Ax-404",
            repo="exemple",
            transport=transport,
            token="jeton-factice",  # nosec B106 # valeur factice
        ).get_issue(26)
        moments = {stamp for _login, stamp in issue.actors}
        self.assertNotIn(datetime(2026, 12, 3, 12, tzinfo=timezone.utc), moments)
        self.assertIn((DEFAULT_AUTHORIZED_AUTHOR, datetime(2026, 12, 3, 8, tzinfo=timezone.utc)), issue.actors)
        self.assertIn((SERVICE_ACTOR, datetime(2026, 12, 3, 11, tzinfo=timezone.utc)), issue.actors)
        change = actor_facts(
            {"event": "labeled", "actor": {"login": DEFAULT_AUTHORIZED_AUTHOR}, "created_at": "2026-12-03T11:50:00Z"}
        )
        self.assertEqual(change, ((DEFAULT_AUTHORIZED_AUTHOR, datetime(2026, 12, 3, 11, 50, tzinfo=timezone.utc)),))

    def test_without_a_database_reading_continues_and_launch_stops(self) -> None:
        opened = _issue(2)
        stopped = ForgeIssue(9, "Stop", "arret", DEFAULT_AUTHORIZED_AUTHOR, labels=(STOP_LABEL,))

        class _Forge:
            def __init__(self) -> None:
                self.reads = 0

            def list_issues(self, *, state: str = "open", labels: Sequence[str] | None = None) -> list[ForgeIssue]:
                del state, labels
                self.reads += 1
                return [opened] if self.reads == 1 else [stopped]

            def get_issue(self, number: int) -> ForgeIssue:
                return opened if number == 2 else stopped

        class _Adapter:
            calls = 0

            def execute(self, request: object) -> object:
                del request
                self.calls += 1
                raise AssertionError("lancement")

        forge = _Forge()
        adapter = _Adapter()
        with self.assertLogs("brain_core.garde", level="INFO") as captured:
            result = run(forge, repository=REPO, clock=FixedClock(), sleep=lambda _duration: None, adapter=adapter)
        self.assertEqual(adapter.calls, 0)
        self.assertGreaterEqual(forge.reads, 2)
        self.assertIsNone(result.ticks[0].phase)
        self.assertIn("reason=sans_base", "\n".join(captured.output))
        self.assertNotIn(BODY, "\n".join(captured.output))

    def test_two_transactions_launch_once_and_record_the_ceiling(self) -> None:
        gate = _Gate()
        guard = PostgresLaunchGuard(_GateConnection(gate), GuardConfig(daily_cap=1))
        barrier = threading.Barrier(2)
        found: list[str] = []
        lock = threading.Lock()

        def worker(number: int) -> None:
            barrier.wait()
            decision = _ask(guard, f"tx-{number}", number=number)
            with lock:
                found.append(decision.reason)

        threads = [threading.Thread(target=worker, args=(number,)) for number in (1, 2)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=5)
            self.assertFalse(thread.is_alive())
        self.assertEqual(gate.peak, 1)
        self.assertEqual(sorted(found), ["plafond_journalier", "premier"])
        self.assertEqual(sum(1 for row in gate.rows if row[1] == "launched"), 1)
        self.assertEqual(sum(1 for row in gate.rows if row[1] == "stopped"), 1)


class TestOpenedControlerFiche(unittest.TestCase):
    def test_a_complete_brief_launches_with_the_supplied_reason(self) -> None:
        guard = MemoryGuard()
        decision = _ask(guard, "premier", number=7)
        self.assertEqual((decision.outcome, decision.reason), ("launched", "premier"))
        self.assertTrue(controler_fiche(BODY).accepte)

    def test_an_incomplete_brief_is_refused_as_brief_incomplet(self) -> None:
        guard = MemoryGuard()
        incomplete = IssueView(
            title="Titre",
            body="### OBJECTIF\nseul\n",
            state="open",
            labels=(MISSION_GO_LABEL,),
        )
        decision = _ask(guard, "incomplet", number=8, view=incomplete)
        self.assertEqual((decision.outcome, decision.reason), ("refused", "brief_incomplet"))

    def test_a_rejected_fiche_never_exposes_controler_motifs(self) -> None:
        guard = MemoryGuard()
        with patch(
            "brain_core.garde.controler_fiche",
            return_value=ControleFiche(False, "fiche_absente", "objectif"),
        ):
            decision = _ask(guard, "trace", number=9)
        self.assertEqual((decision.outcome, decision.reason), ("refused", "brief_incomplet"))
        self.assertEqual(guard.records[0].reason, "brief_incomplet")

    def test_controler_fiche_errors_are_not_swallowed(self) -> None:
        def _boom(_body: object) -> ControleFiche:
            raise RuntimeError("controle-fiche")

        with patch("brain_core.garde.controler_fiche", side_effect=_boom):
            with self.assertRaises(RuntimeError):
                _ask(MemoryGuard(), "erreur", number=10)
