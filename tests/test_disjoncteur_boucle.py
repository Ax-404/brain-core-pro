"""La commande brain-lecture appelle le disjoncteur sans arrêter la lecture."""

from __future__ import annotations

import unittest
from datetime import timedelta

from brain_core.commande import run
from brain_core.contracts import STOP_LABEL, ExecutionStatus
from brain_core.disjoncteur import CONSECUTIVE_FAILURES
from brain_core.forge.ports import ForgeError, ForgeIssue
from brain_core.lecture import HaltCause
from brain_core.orchestrateur import TickOutcome
from tests.test_disjoncteur import (
    WHEN,
    _Adapter,
    _Clock,
    _issue,
    _listen,
)


class _Rounds:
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


class TestBoucle(unittest.TestCase):
    def test_command_blocks_new_launches_and_keeps_reading(self) -> None:
        missions = [_issue(number) for number in (1, 2, 3, 4)]
        forge = _Rounds([missions for _ in range(13)] + [[_issue(9, (STOP_LABEL,))]])
        adapter = _Adapter()
        logger, handler = _listen()
        try:
            result = _lecture(forge, adapter)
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
        joined = "\n".join(handler.found)
        self.assertNotIn("://", joined)
        self.assertNotIn("@", joined)

    def test_command_without_a_failure_does_not_log_or_block(self) -> None:
        mission = _issue(1)
        forge = _Rounds([[mission], [mission], [_issue(9, (STOP_LABEL,))]])
        adapter = _Adapter(ExecutionStatus.SUCCEEDED)
        logger, handler = _listen()
        try:
            result = _lecture(forge, adapter)
        finally:
            logger.removeHandler(handler)
        self.assertEqual(adapter.calls, 1)
        self.assertTrue(result.halted)
        self.assertEqual(handler.found, [])
        execution = result.ticks[1].execution
        if execution is None:
            raise AssertionError("exécution absente")
        self.assertIs(execution.status, ExecutionStatus.SUCCEEDED)


def _lecture(forge: _Rounds, adapter: _Adapter):
    return run(
        forge,
        repository="depot/public",
        interval=timedelta(seconds=5),
        sleep=lambda _duration: None,
        clock=_Clock(WHEN),
        adapter=adapter,
        policy_text=_POLICY,
        connection=_Connection(),  # type: ignore[arg-type]
        environ={"BRAIN_PROJECT_ENV": "prod"},
    )


_POLICY = (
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


if __name__ == "__main__":
    unittest.main()
