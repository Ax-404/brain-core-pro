"""Disjoncteur de lancement : seuil, blocage, refermeture, mémoire."""

from __future__ import annotations

import logging
import unittest
from datetime import datetime, timedelta, timezone

from brain_core.commande import run
from brain_core.contracts import (
    DEFAULT_AUTHORIZED_AUTHOR,
    MISSION_GO_LABEL,
    STOP_LABEL,
    ExecutionRequest,
    ExecutionResult,
    ExecutionStatus,
    IssueRef,
)
from brain_core.disjoncteur import CONSECUTIVE_FAILURES, Disjoncteur, DisjoncteurError
from brain_core.forge.ports import ForgeError, ForgeIssue
from brain_core.garde import GuardConfig, GuardDecision, GuardRecord, IssueView, MemoryGuard
from brain_core.harnais.errors import HarnessRefusedError
from brain_core.lecture import HaltCause
from brain_core.orchestrateur import Orchestrateur, TickOutcome
from brain_core.persistence import ConnectionProtocol


REPO = "depot/public"
WHEN = datetime(2026, 6, 1, 12, tzinfo=timezone.utc)
DELAY = timedelta(seconds=30)
_BODY = "### OBJECTIF\nDonnée.\n### FINI QUAND\ntermine\n### JAMAIS\nrien"


class _Clock:
    def __init__(self, moment: datetime) -> None:
        self.moment = moment

    def __call__(self) -> datetime:
        return self.moment


class _Forge:
    def __init__(self, issues: list[ForgeIssue]) -> None:
        self.issues = issues
        self.reads = 0

    def list_issues(self, *, state: str = "open", labels: object = None) -> list[ForgeIssue]:
        del state, labels
        self.reads += 1
        return list(self.issues)

    def get_issue(self, number: int) -> ForgeIssue:
        for issue in self.issues:
            if issue.number == number:
                return issue
        raise ForgeError("absente")


class _Scripted:
    def __init__(self, rounds: list[list[ForgeIssue]]) -> None:
        self._rounds = rounds
        self._index = 0
        self._current: list[ForgeIssue] = []
        self.reads = 0

    def list_issues(self, *, state: str = "open", labels: object = None) -> list[ForgeIssue]:
        del labels
        self.reads += 1
        self._current = self._rounds[self._index]
        self._index += 1
        return [issue for issue in self._current if issue.state == state]

    def get_issue(self, number: int) -> ForgeIssue:
        for issue in self._current:
            if issue.number == number:
                return issue
        raise ForgeError("absente")


class _Cursor:
    def execute(self, query: str, params: object = None) -> None:
        del query, params

    def fetchone(self) -> None:
        return None

    def fetchall(self) -> list[object]:
        return []

    def close(self) -> None:
        return None


class _Connection:
    def cursor(self) -> _Cursor:
        return _Cursor()

    def commit(self) -> None:
        return None

    def rollback(self) -> None:
        return None

    def close(self) -> None:
        return None


class _Failing:
    def __init__(self) -> None:
        self.calls = 0

    def execute(self, request: object) -> ExecutionResult:
        self.calls += 1
        if not isinstance(request, ExecutionRequest):
            raise AssertionError("demande")
        return ExecutionResult(
            issue=request.mission.issue,
            status=ExecutionStatus.FAILED,
            executed=False,
            summary="Run en échec.",
        )


class _Refusing:
    def __init__(self) -> None:
        self.calls = 0

    def execute(self, request: object) -> ExecutionResult:
        del request
        self.calls += 1
        raise HarnessRefusedError()


class _Succeeding:
    def __init__(self) -> None:
        self.calls = 0

    def execute(self, request: object) -> ExecutionResult:
        self.calls += 1
        if not isinstance(request, ExecutionRequest):
            raise AssertionError("demande")
        return ExecutionResult(
            issue=request.mission.issue,
            status=ExecutionStatus.SUCCEEDED,
            executed=True,
            summary="Run terminé.",
        )


def _issue(
    number: int,
    labels: tuple[str, ...] = (MISSION_GO_LABEL,),
    *,
    actors: tuple[tuple[str, datetime], ...] = (),
) -> ForgeIssue:
    return ForgeIssue(
        number=number,
        title="Mission publique",
        body=_BODY,
        author=DEFAULT_AUTHORIZED_AUTHOR,
        state="open",
        labels=labels,
        actors=actors,
    )


def _breaker() -> Disjoncteur:
    return Disjoncteur(open_for=DELAY)


def _note(status: ExecutionStatus, breaker: Disjoncteur, *, progress: bool = False) -> None:
    breaker.observe_result(
        ExecutionResult(
            issue=IssueRef(repository=REPO, number=1),
            status=status,
            executed=status is ExecutionStatus.SUCCEEDED,
            summary="Résultat de test.",
            runtime_id="tache-1" if progress else None,
            in_progress=progress,
        ),
        now=WHEN,
    )


def _open(breaker: Disjoncteur) -> None:
    for _ in range(CONSECUTIVE_FAILURES):
        _note(ExecutionStatus.FAILED, breaker)
    if breaker.state != "ouvert":
        raise AssertionError(breaker.state)


class _Capture(logging.Handler):
    def __init__(self) -> None:
        super().__init__()
        self.found: list[str] = []

    def emit(self, record: logging.LogRecord) -> None:
        self.found.append(record.getMessage())


def _listen() -> tuple[logging.Logger, _Capture]:
    logger = logging.getLogger("brain_core.disjoncteur")
    handler = _Capture()
    logger.addHandler(handler)
    logger.setLevel(logging.WARNING)
    return logger, handler


class TestSeuil(unittest.TestCase):
    def test_threshold_is_the_existing_constant(self) -> None:
        self.assertEqual(CONSECUTIVE_FAILURES, 3)

    def test_opens_at_the_threshold_and_blocks(self) -> None:
        breaker = _breaker()
        logger, handler = _listen()
        try:
            for _ in range(CONSECUTIVE_FAILURES - 1):
                _note(ExecutionStatus.FAILED, breaker)
            self.assertEqual(breaker.state, "fermé")
            self.assertIsNone(breaker.gate(WHEN, 4))
            self.assertFalse(breaker.circuit.engaged)
            _note(ExecutionStatus.FAILED, breaker)
            self.assertEqual(breaker.state, "ouvert")
            self.assertTrue(breaker.circuit.engaged)
            decision = breaker.gate(WHEN, 4)
        finally:
            logger.removeHandler(handler)
        self.assertIsInstance(decision, GuardDecision)
        assert decision is not None
        self.assertEqual(decision.outcome, "stopped")
        self.assertEqual(decision.reason, "disjoncteur")
        self.assertEqual(handler.found, ["event=disjoncteur etat=ouvert"])
        self.assertNotIn("://", handler.found[0])
        self.assertNotIn("@", handler.found[0])

    def test_success_before_the_threshold_has_no_effect(self) -> None:
        breaker = _breaker()
        logger, handler = _listen()
        try:
            _note(ExecutionStatus.FAILED, breaker)
            _note(ExecutionStatus.FAILED, breaker)
            _note(ExecutionStatus.SUCCEEDED, breaker)
            _note(ExecutionStatus.FAILED, breaker)
            _note(ExecutionStatus.FAILED, breaker)
            self.assertIsNone(breaker.gate(WHEN, 1))
        finally:
            logger.removeHandler(handler)
        self.assertEqual(breaker.state, "fermé")
        self.assertEqual(handler.found, [])

    def test_noop_skipped_and_running_do_not_open(self) -> None:
        breaker = _breaker()
        _note(ExecutionStatus.FAILED, breaker)
        _note(ExecutionStatus.NOOP, breaker)
        _note(ExecutionStatus.FAILED, breaker)
        _note(ExecutionStatus.SKIPPED, breaker)
        _note(ExecutionStatus.FAILED, breaker, progress=True)
        _note(ExecutionStatus.FAILED, breaker)
        self.assertEqual(breaker.state, "fermé")
        self.assertIsNone(breaker.gate(WHEN, 2))

    def test_cursor_refusal_counts_as_a_failure(self) -> None:
        adapter = _Refusing()
        orch = Orchestrateur(repository=REPO, forge=_Forge([_issue(1)]), adapter=adapter, clock=_Clock(WHEN))
        breaker = _breaker()
        orch.use_breaker(breaker.gate, breaker.arm)
        orch.tick()
        executed = orch.tick()
        breaker.observe_result(executed.execution, now=executed.read_at)
        self.assertEqual(adapter.calls, 1)
        self.assertIs(executed.execution.status, ExecutionStatus.FAILED)  # type: ignore[union-attr]
        self.assertEqual(breaker.state, "fermé")
        for _ in range(CONSECUTIVE_FAILURES - 1):
            _note(ExecutionStatus.FAILED, breaker)
        self.assertEqual(breaker.state, "ouvert")


class TestRefermeture(unittest.TestCase):
    def test_stays_open_until_the_injected_delay(self) -> None:
        breaker = _breaker()
        _open(breaker)
        later = WHEN + DELAY - timedelta(seconds=1)
        self.assertIsNotNone(breaker.gate(later, 1))
        self.assertEqual(breaker.state, "ouvert")

    def test_half_open_allows_one_probe_then_blocks(self) -> None:
        breaker = _breaker()
        logger, handler = _listen()
        try:
            _open(breaker)
            moment = WHEN + DELAY
            self.assertIsNone(breaker.gate(moment, 3))
            self.assertEqual(breaker.state, "demi-ouvert")
            breaker.arm()
            blocked = breaker.gate(moment, 3)
        finally:
            logger.removeHandler(handler)
        self.assertIsNotNone(blocked)
        self.assertEqual(
            handler.found,
            ["event=disjoncteur etat=ouvert", "event=disjoncteur etat=demi-ouvert"],
        )

    def test_probe_success_closes_and_resets(self) -> None:
        breaker = _breaker()
        logger, handler = _listen()
        try:
            _open(breaker)
            moment = WHEN + DELAY
            self.assertIsNone(breaker.gate(moment, 1))
            breaker.arm()
            breaker.observe_result(
                ExecutionResult(
                    issue=IssueRef(repository=REPO, number=1),
                    status=ExecutionStatus.SUCCEEDED,
                    executed=True,
                    summary="Essai admis.",
                ),
                now=moment,
            )
        finally:
            logger.removeHandler(handler)
        self.assertEqual(breaker.state, "fermé")
        self.assertFalse(breaker.circuit.engaged)
        self.assertIsNone(breaker.gate(moment, 1))
        self.assertIn("event=disjoncteur etat=fermé", handler.found)
        for _ in range(CONSECUTIVE_FAILURES - 1):
            _note(ExecutionStatus.FAILED, breaker)
        self.assertEqual(breaker.state, "fermé")

    def test_probe_failure_reopens_for_another_delay(self) -> None:
        breaker = _breaker()
        _open(breaker)
        moment = WHEN + DELAY
        breaker.gate(moment, 1)
        breaker.arm()
        _note_at(breaker, ExecutionStatus.FAILED, moment)
        self.assertEqual(breaker.state, "ouvert")
        self.assertIsNotNone(breaker.gate(moment + DELAY - timedelta(seconds=1), 1))
        self.assertEqual(breaker.state, "ouvert")
        self.assertIsNone(breaker.gate(moment + DELAY, 1))
        self.assertEqual(breaker.state, "demi-ouvert")

    def test_restart_starts_closed(self) -> None:
        first = _breaker()
        _open(first)
        second = _breaker()
        self.assertEqual(second.state, "fermé")
        self.assertFalse(second.circuit.engaged)
        self.assertIsNone(second.gate(WHEN, 1))


class TestNegatifs(unittest.TestCase):
    def test_invalid_settings_and_clock_are_refused(self) -> None:
        with self.assertRaises(DisjoncteurError):
            Disjoncteur(open_for=timedelta(0))
        with self.assertRaises(DisjoncteurError):
            Disjoncteur(open_for=DELAY, limit=0)
        with self.assertRaises(DisjoncteurError):
            Disjoncteur(open_for=DELAY, limit=True)  # type: ignore[arg-type]
        breaker = _breaker()
        with self.assertRaises(DisjoncteurError):
            breaker.gate(datetime(2026, 6, 1, 12), 1)
        with self.assertRaises(DisjoncteurError):
            breaker.gate(WHEN, 0)

    def test_stop_still_halts_while_the_breaker_is_open(self) -> None:
        adapter = _Failing()
        orch = Orchestrateur(
            repository=REPO,
            forge=_Forge([_issue(8, (STOP_LABEL,))]),
            adapter=adapter,
            clock=_Clock(WHEN),
        )
        breaker = _breaker()
        _open(breaker)
        orch.use_breaker(breaker.gate, breaker.arm)
        result = orch.tick()
        self.assertIs(result.outcome, TickOutcome.HALTED)
        self.assertEqual(result.halt_cause, HaltCause.STOP_ISSUE)
        self.assertEqual(adapter.calls, 0)

    def test_daily_cap_still_refuses_when_the_breaker_is_closed(self) -> None:
        guard = MemoryGuard(GuardConfig(daily_cap=1))
        adapter = _Succeeding()
        clock = _Clock(WHEN)
        orch = Orchestrateur(
            repository=REPO,
            forge=_Forge([_issue(1), _issue(2)]),
            adapter=adapter,
            clock=clock,
        )
        breaker = _breaker()
        orch.use_launch_guard(guard.claim)
        orch.use_breaker(breaker.gate, breaker.arm)
        _finish(orch, breaker)
        clock.moment = WHEN + timedelta(seconds=1)
        refused = orch.tick()
        self.assertIs(refused.outcome, TickOutcome.INACTIVE)
        self.assertEqual(breaker.state, "fermé")
        self.assertEqual(adapter.calls, 1)
        self.assertIn("plafond_journalier", [item.reason for item in guard.records])

    def test_delay_still_refuses_when_the_breaker_is_closed(self) -> None:
        launched = WHEN - timedelta(hours=1)
        guard = MemoryGuard(
            GuardConfig(min_interval_seconds=21600),
            records=[_record(launched)],
        )
        adapter = _Succeeding()
        orch = Orchestrateur(
            repository=REPO,
            forge=_Forge([
                _issue(1, actors=((DEFAULT_AUTHORIZED_AUTHOR, WHEN - timedelta(minutes=30)),)),
            ]),
            adapter=adapter,
            clock=_Clock(WHEN),
        )
        breaker = _breaker()
        orch.use_launch_guard(guard.claim)
        orch.use_breaker(breaker.gate, breaker.arm)
        result = orch.tick()
        self.assertIs(result.outcome, TickOutcome.INACTIVE)
        self.assertEqual(breaker.state, "fermé")
        self.assertEqual(adapter.calls, 0)
        self.assertEqual(guard.records[-1].reason, "delai_non_ecoule")

    def test_open_breaker_does_not_record_a_launch(self) -> None:
        guard = MemoryGuard()
        adapter = _Failing()
        orch = Orchestrateur(
            repository=REPO,
            forge=_Forge([_issue(1)]),
            adapter=adapter,
            clock=_Clock(WHEN),
        )
        breaker = _breaker()
        _open(breaker)
        orch.use_launch_guard(guard.claim)
        orch.use_breaker(breaker.gate, breaker.arm)
        result = orch.tick()
        self.assertIs(result.outcome, TickOutcome.INACTIVE)
        self.assertEqual(guard.records, [])
        self.assertEqual(adapter.calls, 0)

    def test_unreadable_gate_is_refused(self) -> None:
        orch = Orchestrateur(repository=REPO, forge=_Forge([_issue(1)]), clock=_Clock(WHEN))

        def _bad(now: datetime, number: int) -> GuardDecision:
            del now
            return GuardDecision(outcome="launched", reason="premier", issue_number=number)

        orch.use_breaker(_bad, lambda: None)
        with self.assertRaises(Exception) as caught:
            orch.tick()
        self.assertEqual(caught.exception.__class__.__name__, "InvalidOrchestrateurError")


class TestBoucle(unittest.TestCase):
    def test_command_blocks_new_launches_and_keeps_reading(self) -> None:
        missions = [_issue(number) for number in (1, 2, 3, 4)]
        stop = _issue(9, (STOP_LABEL,))
        forge = _Scripted([missions for _ in range(13)] + [[stop]])
        adapter = _Failing()
        logger, handler = _listen()
        try:
            result = run(
                forge,
                repository=REPO,
                interval=timedelta(seconds=5),
                sleep=lambda duration: None,
                clock=_Clock(WHEN),
                adapter=adapter,
                policy_text=_policy(),
                connection=_as_connection(),
                environ={"BRAIN_PROJECT_ENV": "prod"},
            )
        finally:
            logger.removeHandler(handler)
        self.assertTrue(result.halted)
        self.assertEqual(result.halt_cause, HaltCause.STOP_ISSUE)
        self.assertEqual(adapter.calls, CONSECUTIVE_FAILURES)
        self.assertGreater(forge.reads, CONSECUTIVE_FAILURES)
        self.assertIs(result.ticks[-1].outcome, TickOutcome.INACTIVE)
        self.assertTrue(result.cycles[-1].halted)
        self.assertFalse(result.cycles[-2].halted)
        self.assertEqual(handler.found.count("event=disjoncteur etat=ouvert"), 1)
        self.assertNotIn("event=disjoncteur etat=demi-ouvert", handler.found)
        self.assertNotIn("event=disjoncteur etat=fermé", handler.found)
        self.assertTrue(all("://" not in line and "@" not in line for line in handler.found))

    def test_command_without_a_failure_does_not_log_or_block(self) -> None:
        mission = _issue(1)
        forge = _Scripted([[mission], [mission], [_issue(9, (STOP_LABEL,))]])
        adapter = _Succeeding()
        logger, handler = _listen()
        try:
            result = run(
                forge,
                repository=REPO,
                interval=timedelta(seconds=5),
                sleep=lambda duration: None,
                clock=_Clock(WHEN),
                adapter=adapter,
                policy_text=_policy(),
                connection=_as_connection(),
                environ={"BRAIN_PROJECT_ENV": "prod"},
            )
        finally:
            logger.removeHandler(handler)
        self.assertEqual(adapter.calls, 1)
        self.assertTrue(result.halted)
        self.assertEqual(handler.found, [])
        self.assertIs(result.ticks[1].execution.status, ExecutionStatus.SUCCEEDED)  # type: ignore[union-attr]


def _note_at(breaker: Disjoncteur, status: ExecutionStatus, moment: datetime) -> None:
    breaker.observe_result(
        ExecutionResult(
            issue=IssueRef(repository=REPO, number=1),
            status=status,
            executed=False,
            summary="Essai refusé.",
        ),
        now=moment,
    )


def _finish(orch: Orchestrateur, breaker: Disjoncteur) -> None:
    for _ in range(4):
        result = orch.tick()
        breaker.observe_result(result.execution, now=result.read_at)


def _record(moment: datetime) -> GuardRecord:
    return GuardRecord(
        repository=REPO,
        issue_number=1,
        outcome="launched",
        reason="premier",
        recorded_at=moment,
        view=IssueView(title="Mission publique", body=_BODY, state="open", labels=(MISSION_GO_LABEL,)),
        attempt="essai-precedent",
    )


def _policy() -> str:
    return (
        "palier_par_defaut: A0\n"
        "auto_merge: false\n"
        "issue: A0\n"
        "code: A1\n"
        "approve: A0\n"
        "merge: A0\n"
        "deploy: A0\n"
        "policy_change: A0\n"
        "scope_change: A0\n"
        "mission_launch: A0\n"
    )


def _as_connection() -> ConnectionProtocol:
    return _Connection()  # type: ignore[return-value]


if __name__ == "__main__":
    unittest.main()
