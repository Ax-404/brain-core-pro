"""Reconnexion PostgreSQL de brain-lecture, hors réseau."""

from __future__ import annotations

import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

from brain_core.commande import run
from brain_core.contracts import (
    DEFAULT_AUTHORIZED_AUTHOR,
    MISSION_GO_LABEL,
    STOP_LABEL,
    ExecutionRequest,
    ExecutionResult,
    ExecutionStatus,
)
from brain_core.forge.ports import ForgeError, ForgeIssue
from brain_core.orchestrateur import LoopPhase, Orchestrateur
from brain_core.persistence import (
    DATABASE_URL_ENV,
    RECONNECT_BACKOFF_SECONDS,
    RECONNECT_MAX_FAILURES,
    SwappableConnection,
    is_connection_error,
)
from brain_core.persistence.reconnexion import backoff_delay, recover


EPOCH = datetime(2026, 1, 1, tzinfo=timezone.utc)
REPO = "depot/public"
DSN = "postgresql://lecteur:secret@db.example.invalid:5432/base"


class OperationalError(Exception):
    __module__ = "psycopg"


class InterfaceError(Exception):
    __module__ = "psycopg2.extensions"


class OtherDriverError(Exception):
    __module__ = "sqlite3"


class CutAfterStart(OperationalError):
    """Sous-classe : la détection doit suivre la hiérarchie psycopg."""


class FixedClock:
    def __call__(self) -> datetime:
        return EPOCH


class ScriptedForge:
    def __init__(self, rounds: list[list[ForgeIssue]], log: list[object]) -> None:
        self._rounds = rounds
        self._index = 0
        self._current: list[ForgeIssue] = []
        self.log = log

    def list_issues(self, *, state: str = "open", labels: object = None) -> list[ForgeIssue]:
        del labels
        self.log.append("list")
        self._current = self._rounds[self._index]
        self._index += 1
        return [issue for issue in self._current if issue.state == state]

    def get_issue(self, number: int) -> ForgeIssue:
        self.log.append("get")
        for issue in self._current:
            if issue.number == number:
                return issue
        raise ForgeError("absente")


class RecordingAdapter:
    def __init__(self) -> None:
        self.calls = 0
        self.starts = 0
        self.queries = 0

    @property
    def name(self) -> str:
        return "enregistre"

    def execute(self, request: object) -> object:
        self.calls += 1
        self.starts += 1
        if not isinstance(request, ExecutionRequest):
            raise AssertionError("demande")
        return ExecutionResult(
            issue=request.mission.issue,
            status=ExecutionStatus.SUCCEEDED,
            executed=True,
            summary="ok",
            runtime_id="rt-1",
        )

    def query_runtime(self, request: object, runtime_id: str) -> object:
        self.queries += 1
        if not isinstance(request, ExecutionRequest):
            raise AssertionError("demande")
        return ExecutionResult(
            issue=request.mission.issue,
            status=ExecutionStatus.SUCCEEDED,
            executed=True,
            summary="ok",
            runtime_id=runtime_id,
        )


class _FailingSaveJournal:
    """Journal qui coupe après le start, sur save_open_loop en phase execution."""

    def __init__(self) -> None:
        self._open: dict[str, object] | None = None
        self.saved: list[dict[str, object]] = []
        self.fail_execution_save = True

    def load_open_loop(self) -> dict[str, object] | None:
        return None if self._open is None else dict(self._open)

    def save_open_loop(self, payload: dict[str, object]) -> None:
        if (
            self.fail_execution_save
            and payload.get("phase") == "execution"
        ):
            self.fail_execution_save = False
            raise OperationalError(
                'connection to server at "db.example.invalid" failed'
            )
        self.saved.append(dict(payload))
        if payload.get("finished") is True:
            self._open = None
        else:
            self._open = dict(payload)


class _MemoryForge:
    def __init__(self, issues: list[ForgeIssue]) -> None:
        self.issues = list(issues)

    def list_issues(self, *, state: str = "open", labels: object = None) -> list[ForgeIssue]:
        del labels
        return [issue for issue in self.issues if issue.state == state]

    def get_issue(self, number: int) -> ForgeIssue:
        for issue in self.issues:
            if issue.number == number:
                return issue
        raise ForgeError("absente")


def _issue(number: int, labels: tuple[str, ...]) -> ForgeIssue:
    return ForgeIssue(
        number=number,
        title="Mission publique",
        body=(
            "### OBJECTIF\nDescription publique.\n"
            "### FINI QUAND\ntermine\n### JAMAIS\nrien\n"
            "### CRITÈRES D'ACCEPTATION\nun critère\n"
            "### FICHIERS CONCERNÉS\npaquet/exemple.py\n"
            "### HORS PÉRIMÈTRE\nhors de ce lot\n"
            "### TESTS ATTENDUS\npytest du lot"
        ),
        author=DEFAULT_AUTHORIZED_AUTHOR,
        state="open",
        labels=labels,
    )


def _policy() -> str:
    return (
        "palier_par_defaut: A0\n"
        "auto_merge: false\n"
        "issue: A0\n"
        "code: A2\n"
        "approve: A0\n"
        "merge: A0\n"
        "deploy: A0\n"
        "policy_change: A0\n"
        "scope_change: A0\n"
        "mission_launch: A0\n"
    )


class _Cursor:
    def __init__(self, conn: "_Conn") -> None:
        self._conn = conn

    def execute(self, query: str, params: object = None) -> None:
        self._conn.queries.append((query, params))
        self._conn.calls += 1
        if self._conn.fail_at is not None and self._conn.calls == self._conn.fail_at:
            raise OperationalError("SSL connection has been closed unexpectedly")
        self._rows: list[tuple[object, ...]] = []

    def fetchone(self) -> tuple[object, ...] | None:
        return None

    def fetchall(self) -> list[tuple[object, ...]]:
        return []

    def close(self) -> None:
        return None


class _Conn:
    def __init__(self, *, fail_at: int | None = None) -> None:
        self.fail_at = fail_at
        self.calls = 0
        self.queries: list[tuple[str, object]] = []
        self.closed = 0

    def cursor(self) -> _Cursor:
        return _Cursor(self)

    def commit(self) -> None:
        return None

    def rollback(self) -> None:
        return None

    def close(self) -> None:
        self.closed += 1


def _sleep(log: list[object]) -> object:
    def sleeper(duration: timedelta) -> None:
        log.append(("sleep", duration))

    return sleeper


def _env() -> dict[str, str]:
    return {"BRAIN_PROJECT_ENV": "staging", DATABASE_URL_ENV: DSN}


class TestConnectionErrorDetection(unittest.TestCase):
    def test_detects_psycopg_operational_and_interface_errors(self) -> None:
        self.assertTrue(is_connection_error(OperationalError("coupure")))
        self.assertTrue(is_connection_error(InterfaceError("coupure")))
        self.assertTrue(is_connection_error(CutAfterStart("coupure")))
        wrapped = RuntimeError("x")
        wrapped.__cause__ = OperationalError("y")
        self.assertTrue(is_connection_error(wrapped))
        self.assertFalse(is_connection_error(OtherDriverError("x")))
        self.assertFalse(is_connection_error(ValueError("metier")))
        self.assertFalse(is_connection_error(RuntimeError("x")))


class TestBackoffConstants(unittest.TestCase):
    def test_bounded_schedule_and_default_ceiling(self) -> None:
        self.assertEqual(RECONNECT_BACKOFF_SECONDS, (1, 2, 5, 10, 30))
        self.assertEqual(RECONNECT_MAX_FAILURES, 5)
        self.assertEqual(backoff_delay(1), timedelta(seconds=1))
        self.assertEqual(backoff_delay(5), timedelta(seconds=30))
        self.assertEqual(backoff_delay(9), timedelta(seconds=30))


class TestRecover(unittest.TestCase):
    def test_persistent_open_failure_exits_nonzero(self) -> None:
        holder = SwappableConnection(_Conn())
        sleeps: list[timedelta] = []

        def opener(_config: object, **_kwargs: object) -> object:
            raise OperationalError("indisponible")

        with self.assertRaises(SystemExit) as caught:
            recover(
                holder=holder,
                environ=_env(),
                failures=1,
                sleeper=lambda delay: sleeps.append(delay),
                max_failures=2,
                opener=opener,
            )
        self.assertEqual(caught.exception.code, 1)
        self.assertEqual(sleeps, [timedelta(seconds=1), timedelta(seconds=2)])

    def test_log_has_event_without_dsn_or_secret(self) -> None:
        holder = SwappableConnection(_Conn())
        fresh = _Conn()

        with self.assertLogs("brain_core.garde", level="WARNING") as captured:
            recover(
                holder=holder,
                environ=_env(),
                failures=1,
                sleeper=lambda _delay: None,
                opener=lambda _config, **_kwargs: fresh,
            )
        text = "\n".join(captured.output)
        self.assertIn("event=reconnexion", text)
        self.assertNotIn(DSN, text)
        self.assertNotIn("secret", text)
        self.assertNotIn("example.invalid", text)


class TestLectureReconnect(unittest.TestCase):
    def test_cut_during_iteration_reconnects_without_duplicate_launch(self) -> None:
        log: list[object] = []
        forge = ScriptedForge(
            [
                [_issue(1, (MISSION_GO_LABEL,))],
                [_issue(9, (STOP_LABEL,))],
            ],
            log,
        )
        # fail_at=2 : le premier execute est le load d'apply au démarrage.
        broken = _Conn(fail_at=2)
        holder = SwappableConnection(broken)
        healthy = _Conn()
        opens = {"count": 0}

        def opener(_config: object, **_kwargs: object) -> _Conn:
            opens["count"] += 1
            return healthy

        adapter = RecordingAdapter()
        with patch("brain_core.persistence.reconnexion.open_connection", side_effect=opener):
            with patch("brain_core.commande.open_connection", side_effect=opener):
                with self.assertLogs("brain_core.garde", level="WARNING") as captured:
                    result = run(
                        forge,
                        repository=REPO,
                        interval=timedelta(seconds=1),
                        sleep=_sleep(log),
                        clock=FixedClock(),
                        adapter=adapter,
                        policy_text=_policy(),
                        connection=holder,
                        environ=_env(),
                    )
        self.assertTrue(result.halted)
        self.assertEqual(len(result.ticks), 1)
        self.assertEqual(opens["count"], 1)
        launched = [
            params
            for query, params in healthy.queries + broken.queries
            if isinstance(query, str) and "INSERT INTO launch_guard" in query
            and isinstance(params, tuple)
            and len(params) >= 3
            and params[2] == "launched"
        ]
        self.assertEqual(len(launched), 1)
        self.assertIn("event=reconnexion", "\n".join(captured.output))
        self.assertEqual(adapter.calls, 0)

    def test_persistent_failure_exits_for_supervisor(self) -> None:
        log: list[object] = []
        forge = ScriptedForge([[_issue(1, (MISSION_GO_LABEL,))]], log)
        holder = SwappableConnection(_Conn(fail_at=2))
        host = "db.example.invalid"

        def opener(_config: object, **_kwargs: object) -> _Conn:
            raise OperationalError(f'connection to server at "{host}" failed')

        with patch("brain_core.persistence.reconnexion.open_connection", side_effect=opener):
            with self.assertRaises(SystemExit) as caught:
                run(
                    forge,
                    repository=REPO,
                    interval=timedelta(seconds=1),
                    sleep=_sleep(log),
                    clock=FixedClock(),
                    adapter=RecordingAdapter(),
                    policy_text=_policy(),
                    connection=holder,
                    environ=_env(),
                )
        self.assertEqual(caught.exception.code, 1)
        self.assertIsNone(caught.exception.__cause__)
        self.assertNotIn(host, str(caught.exception))

    def test_cut_after_start_does_not_restart_on_replay(self) -> None:
        """Coupure sur save_open_loop après port.start : pas de second start."""
        journal = _FailingSaveJournal()
        adapter = RecordingAdapter()
        forge = _MemoryForge([_issue(2, (MISSION_GO_LABEL,))])
        orchestrateur = Orchestrateur(
            repository=REPO,
            forge=forge,
            adapter=adapter,
            clock=FixedClock(),
            journal=journal,
        )
        first = orchestrateur.tick()
        self.assertIs(first.phase, LoopPhase.AUTHORIZATION)
        self.assertEqual(adapter.starts, 0)
        with self.assertRaises(OperationalError) as cut:
            orchestrateur.tick()
        self.assertIn("example.invalid", str(cut.exception))
        self.assertEqual(adapter.starts, 1)
        self.assertEqual(adapter.queries, 0)
        orchestrateur.prepare_after_disconnect()
        resumed = orchestrateur.tick()
        self.assertIs(resumed.phase, LoopPhase.EXECUTION)
        self.assertEqual(adapter.starts, 1)
        self.assertEqual(adapter.queries, 0)
        self.assertEqual(
            sum(1 for row in journal.saved if row.get("phase") == "execution"),
            1,
        )
        self.assertIsNotNone(resumed.execution)
        self.assertEqual(resumed.execution.runtime_id, "rt-1")  # type: ignore[union-attr]

    def test_cut_after_in_progress_start_queries_without_second_start(self) -> None:
        journal = _FailingSaveJournal()

        class _RunningAdapter(RecordingAdapter):
            def execute(self, request: object) -> object:
                self.calls += 1
                self.starts += 1
                if not isinstance(request, ExecutionRequest):
                    raise AssertionError("demande")
                return ExecutionResult(
                    issue=request.mission.issue,
                    status=ExecutionStatus.SKIPPED,
                    executed=False,
                    summary="en cours",
                    runtime_id="rt-2",
                    in_progress=True,
                )

        adapter = _RunningAdapter()
        forge = _MemoryForge([_issue(2, (MISSION_GO_LABEL,))])
        orchestrateur = Orchestrateur(
            repository=REPO,
            forge=forge,
            adapter=adapter,
            clock=FixedClock(),
            journal=journal,
        )
        orchestrateur.tick()
        with self.assertRaises(OperationalError):
            orchestrateur.tick()
        self.assertEqual(adapter.starts, 1)
        orchestrateur.prepare_after_disconnect()
        resumed = orchestrateur.tick()
        self.assertEqual(adapter.starts, 1)
        self.assertEqual(adapter.queries, 1)
        self.assertIs(resumed.phase, LoopPhase.EXECUTION)

    def test_unrelated_error_is_not_swallowed(self) -> None:
        log: list[object] = []
        forge = ScriptedForge([[_issue(1, (MISSION_GO_LABEL,))]], log)

        class _BoomCursor(_Cursor):
            def execute(self, query: str, params: object = None) -> None:
                del query, params
                raise ValueError("contrainte metier")

        class _BoomConn(_Conn):
            def cursor(self) -> _BoomCursor:
                return _BoomCursor(self)

        holder = SwappableConnection(_BoomConn())
        with self.assertRaises(ValueError):
            run(
                forge,
                repository=REPO,
                sleep=_sleep(log),
                clock=FixedClock(),
                connection=holder,
                environ=_env(),
                policy_text=_policy(),
                adapter=RecordingAdapter(),
            )

    def test_cut_during_startup_apply_exits_without_dsn(self) -> None:
        log: list[object] = []
        forge = ScriptedForge([[_issue(1, (MISSION_GO_LABEL,))]], log)
        host = "db.example.invalid"

        class _HostileCursor(_Cursor):
            def execute(self, query: str, params: object = None) -> None:
                del query, params
                raise OperationalError(f'connection to server at "{host}" failed')

        class _HostileConn(_Conn):
            def cursor(self) -> _HostileCursor:
                return _HostileCursor(self)

        with self.assertLogs("brain_core.commande", level="WARNING") as captured:
            with self.assertRaises(SystemExit) as caught:
                run(
                    forge,
                    repository=REPO,
                    sleep=_sleep(log),
                    clock=FixedClock(),
                    connection=SwappableConnection(_HostileConn()),
                    environ=_env(),
                    policy_text=_policy(),
                    adapter=RecordingAdapter(),
                )
        self.assertEqual(caught.exception.code, 2)
        self.assertIsNone(caught.exception.__cause__)
        text = "\n".join(captured.output)
        self.assertIn("Connexion à la base impossible.", text)
        self.assertNotIn(DSN, text)
        self.assertNotIn(host, text)
        self.assertNotIn("secret", text)


if __name__ == "__main__":
    unittest.main()
