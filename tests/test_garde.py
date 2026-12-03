"""Garde-fou de relance, hors réseau."""

from __future__ import annotations

import threading
import unittest
from collections.abc import Sequence
from datetime import datetime, timedelta, timezone

from brain_core.contracts import (
    DEFAULT_AUTHORIZED_AUTHOR,
    MISSION_GO_LABEL,
    ExecutionStatus,
)
from brain_core.forge.ports import ForgeIssue
from brain_core.garde import (
    CAP_ENV,
    DEFAULT_DAILY_CAP,
    DEFAULT_MIN_INTERVAL_SECONDS,
    MIN_ENV,
    GuardConfig,
    GuardConfigError,
    IssueView,
    MemoryGuard,
    config_from_env,
    human_event,
)
from brain_core.commande import run
from brain_core.lecture import InvalidLectureError
from brain_core.orchestrateur import Orchestrateur
from brain_core.persistence.launch_guard import PostgresLaunchGuard


REPO = "example.invalid/org/projet"
WHEN = datetime(2026, 12, 3, 12, 0, tzinfo=timezone.utc)
BODY = "corps-secret"


def _view(
    title: str = "Titre",
    *,
    updated_at: datetime | None = None,
    state: str = "open",
) -> IssueView:
    return IssueView(
        title=title,
        body=BODY,
        state=state,
        labels=(MISSION_GO_LABEL,),
        updated_at=updated_at,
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
        guard.claim(
            repository=REPO,
            issue_number=2,
            view=_view(updated_at=WHEN),
            now=WHEN,
            attempt="1",
        )
        changed = _view(title="Titre revu", updated_at=WHEN + timedelta(seconds=1))
        decision = guard.claim(
            repository=REPO,
            issue_number=2,
            view=changed,
            now=WHEN + timedelta(seconds=10),
            attempt="2",
        )
        self.assertEqual(decision.outcome, "refused")
        self.assertEqual(decision.reason, "delai_non_ecoule")
        self.assertTrue(human_event(_view(updated_at=WHEN), changed))
        self.assertFalse(human_event(_view(), _view()))

    def test_daily_cap_stops_and_is_traced(self) -> None:
        guard = MemoryGuard(GuardConfig(daily_cap=3))
        for number in (1, 2, 3):
            decision = guard.claim(
                repository=REPO,
                issue_number=number,
                view=_view(),
                now=WHEN,
                attempt=f"n{number}",
            )
            self.assertEqual(decision.outcome, "launched")
        stopped = guard.claim(
            repository=REPO,
            issue_number=4,
            view=_view(),
            now=WHEN,
            attempt="n4",
        )
        self.assertEqual(stopped.outcome, "stopped")
        self.assertEqual(stopped.reason, "plafond_journalier")
        self.assertEqual(
            [item.outcome for item in guard.records if item.issue_number == 4],
            ["stopped"],
        )

    def test_restart_keeps_the_counter(self) -> None:
        config = GuardConfig()
        first = MemoryGuard(config)
        first.claim(
            repository=REPO,
            issue_number=2,
            view=_view(),
            now=WHEN,
            attempt="1",
        )
        restarted = MemoryGuard(config, records=first.records)
        decision = restarted.claim(
            repository=REPO,
            issue_number=2,
            view=_view(),
            now=WHEN + timedelta(hours=7),
            attempt="2",
        )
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
            decision = guard.claim(
                repository=REPO,
                issue_number=8,
                view=_view(),
                now=WHEN,
                attempt=attempt,
                )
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
            guard.claim(
                repository=REPO,
                issue_number=2,
                view=_view(),
                now=WHEN,
                attempt="journal",
            )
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
        decision = guard.claim(
            repository=REPO,
            issue_number=2,
            view=_view(),
            now=WHEN + timedelta(hours=7),
            attempt="2:2",
        )
        self.assertEqual(decision.outcome, "refused")
        self.assertEqual(decision.reason, "sans_evenement_humain")
        inserted = [params for query, params in connection.queries if "INSERT INTO launch_guard" in query]
        self.assertEqual(len(inserted), 1)
        self.assertEqual(inserted[0][2], "refused")
        self.assertNotIn(BODY, " ".join(query for query, _params in connection.queries if "event=" in query))
