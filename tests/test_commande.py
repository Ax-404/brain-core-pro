"""Tests hors réseau de la commande brain-lecture."""

from __future__ import annotations

import ast
import io
import logging
import os
import sys
import tempfile
import unittest
from collections.abc import Mapping
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from importlib import resources
from pathlib import Path
from unittest.mock import patch

from brain_core import commande
from brain_core.autonomy.fusion_policy import (
    ACTOR,
    SWITCH_ON,
    FusionConstraints,
    FusionObservations,
    FusionPolicyRequest,
)
from brain_core.commande import main, resolve_forge, run
from brain_core.fusion_ci import MergeTarget
from brain_core.persistence import DATABASE_URL_ENV
from brain_core.forge.github import GitHubForge, TransportRequest, github_http_transport
from brain_core.contracts import (
    DEFAULT_AUTHORIZED_AUTHOR,
    MISSION_GO_LABEL,
    STOP_LABEL,
    ExecutionStatus,
)
from brain_core.forge.ports import ForgeError, ForgeIssue
from brain_core.lecture import DEFAULT_READ_INTERVAL, HaltCause


ROOT = Path(__file__).resolve().parents[1]
REPO = "depot/public"
EPOCH = datetime(2026, 1, 1, tzinfo=timezone.utc)


class FixedClock:
    def __call__(self) -> datetime:
        return EPOCH


class ScriptedForge:
    """Forge en mémoire. Chaque lecture consomme un jeu d'issues."""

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


class NotingForge(ScriptedForge):
    """Forge factice qui peut noter une acceptation. Aucun appel réseau."""

    def __init__(
        self,
        rounds: list[list[ForgeIssue]],
        log: list[object],
        case: tuple[MergeTarget, FusionPolicyRequest] | None,
        head: str,
    ) -> None:
        super().__init__(rounds, log)
        self._case = case
        self.head = head
        self.notes: list[tuple[int, str]] = []

    def current_head(self, pull: int) -> str:
        del pull
        return self.head

    def recorded(self, pull: int, sha: str) -> bool:
        return (pull, sha) in self.notes

    def note(self, pull: int, sha: str) -> None:
        self.notes.append((pull, sha))

    def ci_merge_case(self) -> tuple[MergeTarget, FusionPolicyRequest] | None:
        return self._case


class RecordingAdapter:
    def __init__(self, log: list[object]) -> None:
        self.log = log
        self.calls = 0

    @property
    def name(self) -> str:
        return "enregistre"

    def execute(self, request: object) -> object:
        self.calls += 1
        self.log.append("tick")
        from brain_core.contracts import ExecutionRequest, ExecutionResult

        if not isinstance(request, ExecutionRequest):
            raise AssertionError("demande inattendue")
        return ExecutionResult(
            issue=request.mission.issue,
            status=ExecutionStatus.SUCCEEDED,
            executed=True,
            summary="Passage enregistré.",
        )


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


def _policy(*, code: str = "A0") -> str:
    return (
        "palier_par_defaut: A0\n"
        "auto_merge: false\n"
        "issue: A0\n"
        f"code: {code}\n"
        "approve: A0\n"
        "merge: A0\n"
        "deploy: A0\n"
        "policy_change: A0\n"
        "scope_change: A0\n"
        "mission_launch: A0\n"
    )


class _FakeCursor:
    def __init__(self, conn: _FakeConnection) -> None:
        self._conn = conn
        self._rows: list[tuple[object, ...]] = []

    def execute(self, query: str, params: object = None) -> None:
        self._conn.queries.append((query, params))
        if "project_environment" in query and query.startswith("SELECT"):
            self._rows = [] if self._conn.environment is None else [self._conn.environment]
            return
        if "project_environment" in query:
            self._rows = []
            return
        self._rows = self._conn.queued.pop(0) if self._conn.queued else []

    def fetchone(self) -> tuple[object, ...] | None:
        return self._rows[0] if self._rows else None

    def fetchall(self) -> list[tuple[object, ...]]:
        return list(self._rows)

    def close(self) -> None:
        return None


class _FakeConnection:
    def __init__(
        self,
        queued: list[list[tuple[object, ...]]],
        environment: tuple[object, ...] | None = None,
    ) -> None:
        self.queued = queued
        self.environment = environment
        self.queries: list[tuple[str, object]] = []
        self.commits = 0
        self.rollbacks = 0

    def cursor(self) -> _FakeCursor:
        return _FakeCursor(self)

    def commit(self) -> None:
        self.commits += 1

    def rollback(self) -> None:
        self.rollbacks += 1

    def close(self) -> None:
        return None


def _prod(values: dict[str, str] | None = None) -> dict[str, str]:
    copied = {} if values is None else dict(values)
    copied["BRAIN_PROJECT_ENV"] = "prod"
    return copied


def _sleep(log: list[object]) -> object:
    def sleeper(duration: timedelta) -> None:
        log.append(("sleep", duration))

    return sleeper


@contextmanager
def _stderr_journal():
    brain = logging.getLogger("brain_core")
    saved_level = brain.level
    saved_propagate = brain.propagate
    saved_handlers = list(brain.handlers)
    for handler in saved_handlers:
        brain.removeHandler(handler)
    buffer = io.StringIO()
    previous = sys.stderr
    sys.stderr = buffer
    try:
        yield buffer
    finally:
        sys.stderr = previous
        for handler in list(brain.handlers):
            brain.removeHandler(handler)
            handler.close()
        for handler in saved_handlers:
            brain.addHandler(handler)
        brain.setLevel(saved_level)
        brain.propagate = saved_propagate


class TestLectureCommand(unittest.TestCase):
    def test_reads_then_ticks_and_stops_on_the_existing_stop_label(self) -> None:
        log: list[object] = []
        interval = timedelta(seconds=7)
        forge = ScriptedForge(
            [
                [_issue(1, (MISSION_GO_LABEL,))],
                [_issue(2, (STOP_LABEL,))],
            ],
            log,
        )
        adapter = RecordingAdapter(log)
        result = run(
            forge,
            repository=REPO,
            interval=interval,
            sleep=_sleep(log),
            clock=FixedClock(),
            adapter=adapter,
            policy_text=_policy(code="A2"),
            connection=_FakeConnection([]),
        )
        self.assertEqual(
            log,
            ["list", "get", ("sleep", interval), "list", "get"],
        )
        self.assertEqual(adapter.calls, 0)
        self.assertIs(result.ticks[0].phase.value, "authorization")
        self.assertTrue(result.halted)
        self.assertEqual(result.halt_cause, HaltCause.STOP_ISSUE)
        self.assertEqual(result.interval, interval)
        self.assertEqual(len(result.cycles), 2)
        self.assertEqual(len(result.ticks), 1)
        self.assertFalse(result.cycles[0].halted)
        self.assertTrue(result.cycles[1].halted)
        self.assertIsNone(result.ticks[0].execution)

    def test_stop_on_the_first_reading_does_not_tick_or_wait(self) -> None:
        log: list[object] = []
        forge = ScriptedForge([[_issue(4, (STOP_LABEL,))]], log)
        result = run(
            forge,
            repository=REPO,
            interval=timedelta(seconds=3),
            sleep=_sleep(log),
            clock=FixedClock(),
        )
        self.assertEqual(log, ["list", "get"])
        self.assertEqual(result.ticks, ())
        self.assertEqual(result.halt_cause, HaltCause.STOP_ISSUE)

    def test_default_interval_is_five_minutes_and_wait_uses_only_that_duration(self) -> None:
        log: list[object] = []
        forge = ScriptedForge(
            [
                [_issue(1, (MISSION_GO_LABEL,))],
                [_issue(9, (STOP_LABEL,))],
            ],
            log,
        )
        result = run(
            forge,
            repository=REPO,
            sleep=_sleep(log),
            clock=FixedClock(),
            policy_text=_policy(code="A2"),
            connection=_FakeConnection([]),
        )
        self.assertEqual(DEFAULT_READ_INTERVAL, timedelta(minutes=5))
        self.assertEqual(result.interval, DEFAULT_READ_INTERVAL)
        self.assertIn(("sleep", DEFAULT_READ_INTERVAL), log)
        self.assertNotIn(("sleep", timedelta(minutes=1)), log)
        self.assertIs(result.ticks[0].phase.value, "authorization")
        self.assertIsNone(result.ticks[0].execution)

    def test_read_error_stops_without_a_tick(self) -> None:
        log: list[object] = []

        class FailingForge(ScriptedForge):
            def list_issues(self, *, state: str = "open", labels: object = None) -> list[ForgeIssue]:
                del state, labels
                self.log.append("list")
                raise ForgeError("lecture impossible")

        result = run(
            FailingForge([], log),
            repository=REPO,
            sleep=_sleep(log),
            clock=FixedClock(),
        )
        self.assertEqual(log, ["list"])
        self.assertEqual(result.halt_cause, HaltCause.READ_ERROR)
        self.assertEqual(result.ticks, ())

    def test_a0_prepares_and_does_not_call_the_adapter(self) -> None:
        log: list[object] = []
        forge = ScriptedForge([[_issue(1, (MISSION_GO_LABEL,))]], log)
        adapter = RecordingAdapter(log)
        result = run(
            forge,
            repository=REPO,
            sleep=_sleep(log),
            clock=FixedClock(),
            adapter=adapter,
            policy_text=_policy(code="A0"),
        )
        self.assertEqual(log, ["list", "get"])
        self.assertEqual(adapter.calls, 0)
        self.assertTrue(result.prepared)
        self.assertFalse(result.launched)
        self.assertFalse(result.halted)
        self.assertEqual(result.ticks, ())
        self.assertIsNone(result.recorded)

    def test_a0_records_the_decision_on_an_injected_connection(self) -> None:
        log: list[object] = []
        forge = ScriptedForge([[_issue(1, (MISSION_GO_LABEL,))]], log)
        adapter = RecordingAdapter(log)
        now = EPOCH
        connection = _FakeConnection(
            [
                [
                    (
                        1,
                        "github",
                        REPO,
                        1,
                        None,
                        "Mission publique",
                        "Description publique.",
                        DEFAULT_AUTHORIZED_AUTHOR,
                        "open",
                        ("brain/mission-go",),
                        False,
                        None,
                        now,
                        now,
                    )
                ],
                [
                    (
                        7,
                        1,
                        None,
                        "passage",
                        "mission/1",
                        "main",
                        "skipped",
                        False,
                        "Préparé sans exécution : l'action code est A0.",
                        None,
                        now,
                    )
                ],
            ]
        )
        result = run(
            forge,
            repository=REPO,
            sleep=_sleep(log),
            clock=FixedClock(),
            adapter=adapter,
            policy_text=_policy(code="A0"),
            connection=connection,
        )
        self.assertEqual(adapter.calls, 0)
        self.assertTrue(result.prepared)
        self.assertIsNotNone(result.recorded)
        self.assertIs(result.recorded.executed, False)  # type: ignore[union-attr]
        self.assertEqual(result.recorded.status, "skipped")  # type: ignore[union-attr]
        inserted = [
            params
            for query, params in connection.queries
            if "INSERT INTO execution_runs" in query
        ]
        self.assertEqual(len(inserted), 1)
        self.assertIs(inserted[0][6], False)
        self.assertGreaterEqual(connection.commits, 1)
        self.assertEqual(connection.rollbacks, 0)

    def test_injected_forge_is_used_and_the_transport_is_not_called(self) -> None:
        log: list[object] = []
        forge = ScriptedForge([[_issue(4, (STOP_LABEL,))]], log)

        def transport(_request: TransportRequest) -> object:
            raise AssertionError("transport")

        main(
            forge,
            repository=REPO,
            owner="Ax-404",
            token="jeton-factice-exemple",  # nosec B106 # valeur factice
            environ=_prod(),
            transport=transport,
            sleep=_sleep(log),
            clock=FixedClock(),
        )
        self.assertEqual(log, ["list", "get"])

    def test_command_wires_the_prepared_request_to_the_given_transport(self) -> None:
        recorded: list[TransportRequest] = []
        token = "jeton-factice-exemple"  # nosec B105 # valeur factice

        def transport(request: TransportRequest) -> object:
            recorded.append(request)
            if request.path.endswith("/timeline"):
                return []
            if request.method == "GET" and request.path.endswith("/issues"):
                return [
                    {
                        "number": 4,
                        "title": "Arrêt",
                        "body": "Texte",
                        "state": "open",
                        "user": {"login": DEFAULT_AUTHORIZED_AUTHOR},
                        "labels": [{"name": STOP_LABEL}],
                    }
                ]
            return {
                "number": 4,
                "title": "Arrêt",
                "body": "Texte",
                "state": "open",
                "user": {"login": DEFAULT_AUTHORIZED_AUTHOR},
                "labels": [{"name": STOP_LABEL}],
            }

        main(
            owner="Ax-404",
            repository="brain-core-pro",
            token=token,
            environ=_prod(),
            transport=transport,
            sleep=lambda _delay: None,
            clock=FixedClock(),
        )
        self.assertEqual(
            [request.path for request in recorded],
            [
                "/repos/Ax-404/brain-core-pro/issues",
                f"/repos/{DEFAULT_AUTHORIZED_AUTHOR}/brain-core-pro/issues/4/timeline",
                "/repos/Ax-404/brain-core-pro/issues/4",
                f"/repos/{DEFAULT_AUTHORIZED_AUTHOR}/brain-core-pro/issues/4/timeline",
            ],
        )
        self.assertEqual(recorded[0].headers["Authorization"], f"Bearer {token}")
        self.assertNotIn(token, repr(recorded[0]))
        chosen, repository = resolve_forge(
            owner="Ax-404",
            repository="brain-core-pro",
            token=token,
            environ={},
        )
        self.assertIsInstance(chosen, GitHubForge)
        self.assertIs(chosen._transport, github_http_transport)  # type: ignore[attr-defined]
        self.assertEqual(repository, "Ax-404/brain-core-pro")
        self.assertNotIn(token, repr(chosen))

    def test_runtime_is_not_used_unless_requested_and_the_key_is_present(self) -> None:
        log: list[object] = []
        forge = ScriptedForge(
            [
                [_issue(1, (MISSION_GO_LABEL,))],
                [_issue(1, (MISSION_GO_LABEL,))],
                [_issue(9, (STOP_LABEL,))],
            ],
            log,
        )

        def opener(_request: object) -> object:
            raise AssertionError("connexion")

        result = run(
            forge,
            repository=REPO,
            sleep=_sleep(log),
            clock=FixedClock(),
            policy_text=_policy(code="A2"),
            use_runtime=False,
            runtime_opener=opener,
            environ={"CURSOR_API_KEY": "jeton-factice-runtime"},
            connection=_FakeConnection([]),
        )
        self.assertIn("nul", result.ticks[1].execution.summary)  # type: ignore[union-attr]

        missing = run(
            ScriptedForge(
                [
                    [_issue(1, (MISSION_GO_LABEL,))],
                    [_issue(1, (MISSION_GO_LABEL,))],
                    [_issue(9, (STOP_LABEL,))],
                ],
                log,
            ),
            repository=REPO,
            sleep=lambda _delay: None,
            clock=FixedClock(),
            policy_text=_policy(code="A2"),
            use_runtime=True,
            runtime_opener=opener,
            environ={},
            connection=_FakeConnection([]),
        )
        self.assertIn("nul", missing.ticks[1].execution.summary)  # type: ignore[union-attr]

    def test_a0_does_not_launch_even_when_runtime_is_requested(self) -> None:
        log: list[object] = []
        calls: list[object] = []

        def opener(request: object) -> object:
            calls.append(request)
            raise AssertionError("connexion")

        result = run(
            ScriptedForge([[_issue(1, (MISSION_GO_LABEL,))]], log),
            repository=REPO,
            sleep=_sleep(log),
            clock=FixedClock(),
            policy_text=_policy(code="A0"),
            use_runtime=True,
            runtime_opener=opener,
            environ={"CURSOR_API_KEY": "jeton-factice-runtime"},
        )
        self.assertEqual(calls, [])
        self.assertTrue(result.prepared)
        self.assertFalse(result.launched)
        self.assertEqual(log, ["list", "get"])

    def test_requested_runtime_uses_the_fake_transport(self) -> None:
        seen: list[tuple[str, str]] = []

        class _Response:
            def __init__(self, payload: bytes) -> None:
                self._payload = payload

            def read(self) -> bytes:
                return self._payload

            def close(self) -> None:
                return None

        def opener(request: object) -> _Response:
            method = request.get_method()  # type: ignore[attr-defined]
            url = request.full_url  # type: ignore[attr-defined]
            seen.append((method, url))
            if method == "POST":
                return _Response(b'{"id":"passage-1","status":"CREATING"}')
            return _Response(b'{"id":"passage-1","status":"FINISHED"}')

        result = run(
            ScriptedForge(
                [
                    [_issue(1, (MISSION_GO_LABEL,))],
                    [_issue(1, (MISSION_GO_LABEL,))],
                    [_issue(9, (STOP_LABEL,))],
                ],
                [],
            ),
            repository=REPO,
            sleep=lambda _delay: None,
            clock=FixedClock(),
            policy_text=_policy(code="A2"),
            use_runtime=True,
            runtime_opener=opener,
            environ={"CURSOR_API_KEY": "jeton-factice-runtime"},
            connection=_FakeConnection([]),
        )
        self.assertEqual(
            seen,
            [
                ("POST", "https://api.cursor.com/v0/agents"),
                ("GET", "https://api.cursor.com/v0/agents/passage-1"),
            ],
        )
        self.assertEqual(result.ticks[1].execution.status, ExecutionStatus.SUCCEEDED)  # type: ignore[union-attr]

    def test_entry_point_without_a_forge_makes_no_call(self) -> None:
        with self.assertRaises(SystemExit) as caught:
            main(environ={})
        self.assertEqual(caught.exception.code, 2)

    def test_installed_command_without_owner_or_repository_exits_2(self) -> None:
        def transport(_request: TransportRequest) -> object:
            raise AssertionError("transport")

        with self.assertRaises(SystemExit) as caught:
            main(environ={}, transport=transport)
        self.assertEqual(caught.exception.code, 2)

    def test_positional_owner_and_repository_reach_resolve_forge(self) -> None:
        with patch("brain_core.commande.resolve_forge", side_effect=SystemExit(2)) as spy:
            with self.assertRaises(SystemExit):
                main("Ax-404", "brain-core-pro", environ=_prod())
        self.assertEqual(spy.call_args.kwargs["owner"], "Ax-404")
        self.assertEqual(spy.call_args.kwargs["repository"], "brain-core-pro")

    def test_the_installed_entry_reads_argv_and_environ(self) -> None:
        env = {
            "BRAIN_PROJECT_ENV": "staging",
            "BRAIN_ALLOWED_REPOSITORIES": "Ax-404/brain-core-pro",
            "GITHUB_TOKEN": "jeton-factice",  # nosec B105 # valeur factice
        }
        seen: dict[str, object] = {}

        def stop(*_args: object, **kwargs: object) -> None:
            raw = kwargs.get("environ")
            if isinstance(raw, Mapping):
                kwargs["environ"] = dict(raw)
            seen.update(kwargs)
            raise SystemExit(2)

        with patch.dict(os.environ, env, clear=True):
            with patch.object(commande.sys, "argv", ["outil", "Ax-404", "brain-core-pro"]):
                with patch("brain_core.commande.resolve_forge", side_effect=stop):
                    with self.assertRaises(SystemExit):
                        commande.console()
        self.assertEqual(seen.get("owner"), "Ax-404")
        self.assertEqual(seen.get("repository"), "brain-core-pro")
        passed = seen.get("environ")
        self.assertIsInstance(passed, Mapping)
        found = passed.get("BRAIN_PROJECT_ENV") if isinstance(passed, Mapping) else None
        self.assertEqual(found, "staging")

    def test_installed_argv_reaches_resolve_forge(self) -> None:
        with patch("brain_core.commande.resolve_forge", side_effect=SystemExit(2)) as spy:
            with patch.object(commande.sys, "argv", ["brain-lecture", "Ax-404", "brain-core-pro"]):
                with self.assertRaises(SystemExit):
                    main(environ=_prod())
        self.assertEqual(spy.call_args.kwargs["owner"], "Ax-404")
        self.assertEqual(spy.call_args.kwargs["repository"], "brain-core-pro")

    def test_environment_owner_and_repository_reach_resolve_forge(self) -> None:
        with patch("brain_core.commande.resolve_forge", side_effect=SystemExit(2)) as spy:
            with self.assertRaises(SystemExit):
                main(
                    environ=_prod({
                        "BRAIN_GITHUB_OWNER": "Ax-404",
                        "BRAIN_GITHUB_REPOSITORY": "brain-core-pro",
                    })
                )
        self.assertEqual(spy.call_args.kwargs["owner"], "Ax-404")
        self.assertEqual(spy.call_args.kwargs["repository"], "brain-core-pro")

    def test_one_missing_argument_is_read_from_the_environment(self) -> None:
        with patch("brain_core.commande.resolve_forge", side_effect=SystemExit(2)) as spy:
            with self.assertRaises(SystemExit):
                main(
                    "Ax-404",
                    environ=_prod({"BRAIN_GITHUB_REPOSITORY": "brain-core-pro"}),
                )
        self.assertEqual(spy.call_args.kwargs["owner"], "Ax-404")
        self.assertEqual(spy.call_args.kwargs["repository"], "brain-core-pro")

    def test_missing_token_still_exits_2(self) -> None:
        def transport(_request: TransportRequest) -> object:
            raise AssertionError("transport")

        with self.assertRaises(SystemExit) as caught:
            main("Ax-404", "brain-core-pro", environ=_prod(), transport=transport)
        self.assertEqual(caught.exception.code, 2)

    def test_defined_database_url_passes_the_opened_connection_then_closes_it(self) -> None:
        dsn, _host, _user, _secret = _database_parts(port="5432")
        opened = _MemoryConnection()
        seen: list[object] = []

        def opener(config: object, *, driver: object = None) -> _MemoryConnection:
            del driver
            self.assertEqual(getattr(config, "dsn", None), dsn)
            return opened

        def spy_run(*args: object, **kwargs: object) -> object:
            seen.append(kwargs.get("connection"))
            return run(*args, **kwargs)

        log: list[object] = []
        forge = ScriptedForge([[_issue(4, (STOP_LABEL,))]], log)
        with patch("brain_core.commande.open_connection", side_effect=opener):
            with patch("brain_core.commande.run", side_effect=spy_run):
                main(
                    forge,
                    repository=REPO,
                    environ=_prod({DATABASE_URL_ENV: dsn}),
                    clock=FixedClock(),
                    sleep=_sleep(log),
                )
        self.assertEqual(len(seen), 1)
        wrapped = seen[0]
        self.assertIsInstance(wrapped, commande.SwappableConnection)
        self.assertIs(wrapped._inner, opened)
        self.assertEqual(opened.closed, 1)
        self.assertEqual(log, ["list", "get"])

        failed = _MemoryConnection()

        def fail_run(*args: object, **kwargs: object) -> object:
            del args, kwargs
            raise RuntimeError("arret")

        with patch("brain_core.commande.open_connection", return_value=failed):
            with patch("brain_core.commande.run", side_effect=fail_run):
                with self.assertRaises(RuntimeError):
                    main(
                        forge,
                        repository=REPO,
                        environ=_prod({DATABASE_URL_ENV: dsn}),
                        clock=FixedClock(),
                    )
        self.assertEqual(failed.closed, 1)

    def test_absent_database_url_reads_without_writing(self) -> None:
        log: list[object] = []
        forge = ScriptedForge([[_issue(4, (STOP_LABEL,))]], log)

        def opener(*_args: object, **_kwargs: object) -> object:
            raise AssertionError("ouverture")

        with patch("brain_core.commande.open_connection", side_effect=opener):
            main(
                forge,
                repository=REPO,
                environ=_prod(),
                clock=FixedClock(),
                sleep=_sleep(log),
            )
        self.assertEqual(log, ["list", "get"])

    def test_invalid_database_address_stops_without_echoing_it(self) -> None:
        dsn, host, user, secret = _database_parts(port="mauvais")
        log: list[object] = []
        forge = ScriptedForge([[_issue(4, (STOP_LABEL,))]], log)

        def opener(*_args: object, **_kwargs: object) -> object:
            raise AssertionError("ouverture")

        with patch("brain_core.commande.open_connection", side_effect=opener):
            with self.assertRaises(SystemExit) as caught:
                main(
                    forge,
                    repository=REPO,
                    environ=_prod({DATABASE_URL_ENV: dsn}),
                    clock=FixedClock(),
                )
        message = str(caught.exception)
        self.assertNotIn(host, message)
        self.assertNotIn(user, message)
        self.assertNotIn(secret, message)
        self.assertNotIn(dsn, message)
        self.assertEqual(log, [])

    def test_installed_command_requests_runtime_only_when_the_key_is_non_empty(self) -> None:
        def rounds() -> list[list[ForgeIssue]]:
            return [
                [_issue(1, (MISSION_GO_LABEL,))],
                [_issue(1, (MISSION_GO_LABEL,))],
                [_issue(9, (STOP_LABEL,))],
            ]

        class _Response:
            def __init__(self, payload: bytes) -> None:
                self._payload = payload

            def read(self) -> bytes:
                return self._payload

            def close(self) -> None:
                return None

        def blocked(_request: object) -> _Response:
            raise AssertionError("connexion")

        absent: list[object] = []
        main(
            ScriptedForge(rounds(), absent),
            repository=REPO,
            environ=_prod(),
            clock=FixedClock(),
            sleep=lambda _delay: None,
            runtime_opener=blocked,
        )
        self.assertEqual(absent, ["list", "get", "list", "get", "list", "get"])

        blank: list[object] = []
        main(
            ScriptedForge(rounds(), blank),
            repository=REPO,
            environ=_prod({"CURSOR_API_KEY": "   "}),
            clock=FixedClock(),
            sleep=lambda _delay: None,
            runtime_opener=blocked,
        )
        self.assertEqual(blank, ["list", "get", "list", "get", "list", "get"])

        held: list[object] = []
        main(
            ScriptedForge(rounds(), held),
            repository=REPO,
            environ=_prod({"CURSOR_API_KEY": "jeton-factice-runtime"}),
            clock=FixedClock(),
            sleep=lambda _delay: None,
            runtime_opener=blocked,
            use_runtime=False,
        )
        self.assertEqual(held, ["list", "get", "list", "get", "list", "get"])

        seen: list[tuple[str, str]] = []

        def opener(request: object) -> _Response:
            method = request.get_method()  # type: ignore[attr-defined]
            url = request.full_url  # type: ignore[attr-defined]
            self.assertNotIn("jeton-factice-runtime", url)
            seen.append((method, url))
            if method == "POST":
                return _Response(b'{"id":"passage-1","status":"CREATING"}')
            return _Response(b'{"id":"passage-1","status":"FINISHED"}')

        present: list[object] = []
        main(
            ScriptedForge(rounds(), present),
            repository=REPO,
            environ=_prod({"CURSOR_API_KEY": "jeton-factice-runtime"}),
            clock=FixedClock(),
            sleep=lambda _delay: None,
            runtime_opener=opener,
            connection=_FakeConnection([], environment=("prod", EPOCH, "promotion")),
        )
        self.assertEqual(
            seen,
            [
                ("POST", "https://api.cursor.com/v0/agents"),
                ("GET", "https://api.cursor.com/v0/agents/passage-1"),
            ],
        )
        self.assertEqual(present, ["list", "get", "list", "get", "list", "get"])

    def test_a0_still_reads_once_without_adapter_or_loop(self) -> None:
        log: list[object] = []
        forge = ScriptedForge([[_issue(1, (MISSION_GO_LABEL,))]], log)
        adapter = RecordingAdapter(log)
        main(
            forge,
            repository=REPO,
            environ=_prod(),
            clock=FixedClock(),
            sleep=_sleep(log),
            adapter=adapter,
            policy_text=_policy(code="A0"),
        )
        self.assertEqual(log, ["list", "get"])
        self.assertEqual(adapter.calls, 0)

    def test_entry_point_prints_the_cycle_journal_on_stderr(self) -> None:
        log: list[object] = []
        with _stderr_journal() as buffer:
            main(
                ScriptedForge([[_issue(1, (MISSION_GO_LABEL,))]], log),
                repository=REPO,
                environ=_prod(),
                clock=FixedClock(),
                sleep=_sleep(log),
                policy_text=_policy(code="A0"),
            )
            main(
                ScriptedForge([[_issue(2, (MISSION_GO_LABEL,))]], log),
                repository=REPO,
                environ=_prod(),
                clock=FixedClock(),
                sleep=_sleep(log),
                policy_text=_policy(code="A0"),
            )
            text = buffer.getvalue()
            handlers = [
                item
                for item in logging.getLogger("brain_core").handlers
                if item.name == "brain-lecture"
            ]
        lines = [line for line in text.splitlines() if line]
        self.assertEqual(len(handlers), 1)
        self.assertEqual(len(lines), 8)
        self.assertTrue(all(line[0:4].isdigit() for line in lines))
        self.assertEqual(sum(" INFO brain_core.cycle_journal " in line for line in lines), 4)
        self.assertEqual(sum('"kind":"summary"' in line for line in lines), 2)

    def test_invalid_log_level_falls_back_to_info(self) -> None:
        hidden = "introuvable"
        log: list[object] = []
        with _stderr_journal() as buffer:
            main(
                ScriptedForge([[_issue(1, (MISSION_GO_LABEL,))]], log),
                repository=REPO,
                environ=_prod({"BRAIN_LOG_LEVEL": hidden}),
                clock=FixedClock(),
                sleep=_sleep(log),
                policy_text=_policy(code="A0"),
            )
            text = buffer.getvalue()
        self.assertIn(" INFO brain_core.cycle_journal ", text)
        self.assertIn('"kind":"summary"', text)
        self.assertNotIn(hidden, text)

    def test_merge_a2_refuses_automation_when_the_switch_is_absent(self) -> None:
        log: list[object] = []
        hidden = "valeur-qui-ne-doit-pas-sortir"
        result = run(
            ScriptedForge([[_issue(1, (MISSION_GO_LABEL,))]], log),
            repository=REPO,
            environ={"BRAIN_AUTO_MERGE": hidden},
            clock=FixedClock(),
            sleep=_sleep(log),
            policy_text=_policy(code="A0").replace("merge: A0\n", "merge: A2\n"),
        )
        self.assertTrue(result.prepared)
        self.assertFalse(result.launched)
        self.assertIs(result.merges, False)
        self.assertIn("switch_refused", result.automation_reasons)
        self.assertNotIn(hidden, " ".join(result.automation_reasons))
        absent = run(
            ScriptedForge([[_issue(2, (MISSION_GO_LABEL,))]], log),
            repository=REPO,
            environ={},
            clock=FixedClock(),
            sleep=_sleep(log),
            policy_text=_policy(code="A0").replace("merge: A0\n", "merge: A2\n"),
        )
        self.assertIs(absent.merges, False)
        self.assertIn("switch_absent", absent.automation_reasons)

    def test_command_triggers_the_ci_merge_on_a_fake_forge(self) -> None:
        log: list[object] = []
        head = "c" * 40
        ready = FusionPolicyRequest(
            paths=("src/brain_core/lecture.py",),
            observations=FusionObservations(
                test_green=True,
                secrets_green=True,
                verification="success",
                posted_by_expected_app=True,
                up_to_date=True,
                verdict="PRÊT",
                head_sha=head,
                observed_sha=head,
            ),
            constraints=FusionConstraints(
                destructive_migration=False,
                rollback_possible=True,
                actor=ACTOR,
                switch=SWITCH_ON,
                redeployed=True,
                status_live=True,
            ),
        )
        target = MergeTarget(repository=REPO, pull=9, head_sha=head)
        forge = NotingForge(
            [[_issue(3, (MISSION_GO_LABEL,))]],
            log,
            (target, ready),
            head,
        )
        result = run(
            forge,
            repository=REPO,
            environ={"BRAIN_AUTO_MERGE": SWITCH_ON},
            clock=FixedClock(),
            sleep=_sleep(log),
            policy_text=_policy(code="A0").replace("merge: A0\n", "merge: A2\n"),
        )
        self.assertTrue(result.prepared)
        self.assertFalse(result.launched)
        self.assertIs(result.merges, False)
        self.assertEqual(result.automation_reasons, ())
        self.assertEqual(forge.notes, [(9, head)])
        quiet = NotingForge([[_issue(4, (MISSION_GO_LABEL,))]], log, None, head)
        refused = run(
            quiet,
            repository=REPO,
            environ={},
            clock=FixedClock(),
            sleep=_sleep(log),
            policy_text=_policy(code="A0").replace("merge: A0\n", "merge: A2\n"),
        )
        self.assertIs(refused.merges, False)
        self.assertIn("indeterminate", refused.automation_reasons)
        self.assertEqual(quiet.notes, [])

    def test_policy_is_read_from_the_checkout_and_from_a_package_without_docs(self) -> None:
        expected = (ROOT / "docs" / "politique-autonomie.yml").read_text(encoding="utf-8")
        self.assertEqual(commande._default_policy_text(), expected)
        packaged = resources.files("brain_core").joinpath("politique-autonomie.yml")
        self.assertEqual(packaged.read_text(encoding="utf-8"), expected)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            package = root / "brain_core"
            package.mkdir()
            (package / "politique-autonomie.yml").write_text(expected, encoding="utf-8")
            self.assertFalse((root / "docs").exists())
            missing = root / "docs" / "politique-autonomie.yml"
            self.assertFalse(missing.is_file())
            self.assertEqual(commande._policy_text(missing, package), expected)

    def test_sources_do_not_open_a_client_or_the_harness(self) -> None:
        path = ROOT / "src" / "brain_core" / "commande.py"
        content = path.read_text(encoding="utf-8")
        tree = ast.parse(content)
        modules: list[str] = []
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                modules.extend(alias.name for alias in node.names)
            elif isinstance(node, ast.ImportFrom):
                modules.append(node.module or "")
        joined = " ".join(modules)
        self.assertNotIn("gitea", joined)
        self.assertNotIn("urllib", joined)
        self.assertIn("open_connection", content)
        self.assertNotIn("socket", content)
        self.assertNotIn("webhook", content.lower())
        project = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
        self.assertIn('brain-lecture = "brain_core.commande:console"', project)


class _MemoryCursor:
    def __init__(self) -> None:
        self._row: tuple[object, ...] | None = None

    def execute(self, query: str, params: object = None) -> None:
        del params
        if "project_environment" in query and query.startswith("SELECT"):
            self._row = ("prod", EPOCH, "promotion")
            return
        raise AssertionError("curseur")

    def fetchone(self) -> tuple[object, ...] | None:
        return self._row

    def fetchall(self) -> list[tuple[object, ...]]:
        return []

    def close(self) -> None:
        return None


class _MemoryConnection:
    def __init__(self) -> None:
        self.closed = 0

    def cursor(self) -> _MemoryCursor:
        return _MemoryCursor()

    def commit(self) -> None:
        return None

    def rollback(self) -> None:
        return None

    def close(self) -> None:
        self.closed += 1


def _database_parts(*, port: str) -> tuple[str, str, str, str]:
    host = "db." + "example.invalid"
    user = "lecteur"
    secret = "mot" + "factice"
    dsn = "postgresql://" + user + ":" + secret + "@" + host + ":" + port + "/base"
    return dsn, host, user, secret


if __name__ == "__main__":
    unittest.main()
