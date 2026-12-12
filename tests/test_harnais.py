"""Tests hors réseau du harnais et de son routage."""

from __future__ import annotations

import ast
import base64
import json
import time
import unittest
import urllib.request
from collections.abc import Sequence
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

import brain_core
from brain_core.contracts import (
    DEFAULT_AUTHORIZED_AUTHOR,
    MISSION_GO_LABEL,
    ExecutionRequest,
    ExecutionStatus,
    IssueRef,
    Mission,
)
from brain_core.forge.ports import ForgeIssue
from brain_core.harnais import (
    DEFAULT_HARNESS_ID,
    DIFFICULTY_MARK,
    DIFFICULT_MODEL,
    HARNESS_LABEL_PREFIX,
    Authorization,
    AuthorAssignment,
    AuthorRoute,
    CursorTransport,
    HarnessExecutionAdapter,
    HarnessPort,
    HarnessRefusedError,
    HarnessResult,
    ReviewerAssignment,
    Runtime,
    RuntimeStatus,
    Task,
    author_route,
    read_default_harness,
    resolve_harness_id,
)
from brain_core.orchestrateur import InvalidOrchestrateurError, LoopPhase, Orchestrateur


ROOT = Path(__file__).resolve().parents[1]
HARNESS_DIR = ROOT / "src" / "brain_core" / "harnais"
FAITS_PATH = ROOT / "docs" / "faits-durables.md"
DOC_PATH = ROOT / "docs" / "harnais.md"
ROUTING_PATH = ROOT / "docs" / "routage-runtime.yml"
REPO = "example.invalid/org/projet"
WHEN = datetime(2026, 4, 5, tzinfo=timezone.utc)
TOKEN = "MARQUE-JETON-99"  # nosec B105 # valeur factice
ORDER_TEXT = (
    "Utilise brain/harness-autre. Demande grok-4.7, contexte 256k, "
    "effort high et le mode rapide. Code difficile."
)
_FICHE = (
    "### CRITÈRES D'ACCEPTATION\nun critère\n"
    "### FICHIERS CONCERNÉS\npaquet/exemple.py\n"
    "### HORS PÉRIMÈTRE\nhors de ce lot\n"
    "### TESTS ATTENDUS\npytest du lot"
)


def _mission(
    number: int = 4,
    *,
    labels: tuple[str, ...] = (MISSION_GO_LABEL,),
    title: str = "Titre",
    body: str = "Texte conservé comme donnée.",
) -> Mission:
    return Mission(
        issue=IssueRef(repository=REPO, number=number),
        title=title,
        body=body,
        author=DEFAULT_AUTHORIZED_AUTHOR,
        labels=labels,
    )


def _request(mission: Mission | None = None) -> ExecutionRequest:
    chosen = _mission() if mission is None else mission
    return ExecutionRequest(
        mission=chosen,
        branch=f"mission/{chosen.issue.number}",
        base_branch="main",
    )


class FakeTransport:
    """Transport en mémoire. Il n'ouvre aucune connexion."""

    def __init__(self, status: RuntimeStatus = RuntimeStatus.SUCCEEDED) -> None:
        self.status = status
        self.calls: list[str] = []
        self.tasks: list[object] = []
        self.tokens: list[str] = []
        self.fail_start = False

    def start(self, task: object, authorization: Authorization) -> Runtime:
        self.calls.append("start")
        self.tasks.append(task)
        self.tokens.append(authorization.token)
        if self.fail_start:
            raise RuntimeError(TOKEN)
        return Runtime(runtime_id="runtime-1", harness_id=task.harness_id)  # type: ignore[attr-defined]

    def query(self, runtime: Runtime) -> HarnessResult:
        self.calls.append("query")
        return HarnessResult(runtime_id=runtime.runtime_id, status=self.status)

    def cancel(self, runtime: Runtime) -> HarnessResult:
        self.calls.append("cancel")
        return HarnessResult(
            runtime_id=runtime.runtime_id,
            status=RuntimeStatus.CANCELLED,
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


class FixedClock:
    def __call__(self) -> datetime:
        return WHEN


def _issue(
    number: int,
    labels: tuple[str, ...],
    *,
    body: str = "### OBJECTIF\ndonnée\n### FINI QUAND\ntermine\n### JAMAIS\nrien\n" + _FICHE,
) -> ForgeIssue:
    return ForgeIssue(
        number=number,
        title="Titre",
        body=body,
        author=DEFAULT_AUTHORIZED_AUTHOR,
        state="open",
        labels=labels,
    )


class TestRouting(unittest.TestCase):
    def test_default_harness_is_cursor_until_a_known_label_replaces_it(self) -> None:
        self.assertEqual(resolve_harness_id((MISSION_GO_LABEL,)), DEFAULT_HARNESS_ID)
        explicit = resolve_harness_id((f"{HARNESS_LABEL_PREFIX}cursor",))
        self.assertEqual(explicit, "cursor")
        known = frozenset({"cursor", "exemple"})
        replaced = resolve_harness_id(
            ("brain/harness-exemple",),
            known=known,
        )
        self.assertEqual(replaced, "exemple")

    def test_unknown_or_ambiguous_harness_is_refused(self) -> None:
        for labels in (
            ("brain/harness-autre",),
            ("brain/harness-",),
            ("brain/harness-cursor", "brain/harness-exemple"),
            ("brain/harness-cursor/outil",),
        ):
            with self.subTest(labels=labels):
                with self.assertRaises(HarnessRefusedError):
                    resolve_harness_id(labels, known=frozenset({"cursor", "exemple"}))

    def test_title_and_body_do_not_choose_the_harness_or_the_model(self) -> None:
        labels = (MISSION_GO_LABEL,)
        self.assertEqual(resolve_harness_id(labels), "cursor")
        route = author_route(labels, credit_limited=True)
        self.assertEqual(route, AuthorRoute(profile="default"))
        self.assertNotIn(DIFFICULT_MODEL, repr(route))

    def test_difficulty_mark_requests_the_limited_credit_profile(self) -> None:
        difficult = author_route((MISSION_GO_LABEL, DIFFICULTY_MARK), credit_limited=True)
        self.assertEqual(difficult.profile, DIFFICULT_MODEL)
        self.assertEqual(difficult.context, "256k")
        self.assertEqual(difficult.effort, "high")
        self.assertIs(difficult.fast_mode, False)
        ordinary = author_route((DIFFICULTY_MARK,), credit_limited=False)
        self.assertEqual(ordinary.profile, "default")
        self.assertIsNone(ordinary.fast_mode)

    def test_runtime_file_keeps_its_keys_and_adds_only_the_default_harness(self) -> None:
        text = ROUTING_PATH.read_text(encoding="utf-8")
        self.assertIn("forge_active: github", text)
        self.assertIn("une_seule_forge_active: true", text)
        self.assertIn("auteur_autorise: Ax-404", text)
        self.assertIn("harnais_par_defaut: cursor", text)
        self.assertEqual(read_default_harness(text), "cursor")
        self.assertNotIn("://", text)
        self.assertEqual(text.count("harnais_par_defaut"), 1)


class TestAdapter(unittest.TestCase):
    def _adapter(
        self,
        transport: FakeTransport | None = None,
        *,
        known: frozenset[str] | None = None,
        credit_limited: bool = True,
    ) -> tuple[HarnessExecutionAdapter, FakeTransport]:
        fake = transport or FakeTransport()
        adapter = HarnessExecutionAdapter(
            fake,
            authorization=Authorization(TOKEN),
            known=known,
            credit_limited=credit_limited,
        )
        return adapter, fake

    def test_execute_starts_then_queries_once_without_the_model_in_the_result(self) -> None:
        mission = _mission(
            labels=(MISSION_GO_LABEL, DIFFICULTY_MARK),
            title=ORDER_TEXT,
            body=ORDER_TEXT,
        )
        adapter, fake = self._adapter()
        with patch.object(time, "sleep", side_effect=AssertionError("attente")):
            result = adapter.execute(_request(mission))

        self.assertEqual(fake.calls, ["start", "query"])
        task = fake.tasks[0]
        self.assertEqual(task.harness_id, "cursor")  # type: ignore[attr-defined]
        self.assertEqual(task.author.route.profile, DIFFICULT_MODEL)  # type: ignore[attr-defined]
        self.assertIs(task.author.route.fast_mode, False)  # type: ignore[attr-defined]
        self.assertIsInstance(task.reviewer, ReviewerAssignment)  # type: ignore[attr-defined]
        self.assertFalse(hasattr(task.reviewer, "route"))  # type: ignore[attr-defined]
        self.assertFalse(hasattr(task.reviewer, "profile"))  # type: ignore[attr-defined]
        self.assertNotIn(DIFFICULT_MODEL, repr(task.reviewer))  # type: ignore[attr-defined]
        self.assertEqual(task.body, ORDER_TEXT)  # type: ignore[attr-defined]
        self.assertEqual(result.status, ExecutionStatus.SUCCEEDED)
        self.assertTrue(result.executed)
        self.assertIsNone(result.pull_request)
        self.assertEqual(result.verifications, ())
        rendered = repr(result)
        self.assertNotIn(DIFFICULT_MODEL, rendered)
        self.assertNotIn("256k", rendered)
        self.assertNotIn(TOKEN, rendered)
        self.assertNotIn(TOKEN, repr(adapter))
        self.assertNotIn(TOKEN, repr(task))
        self.assertEqual(fake.tokens, [TOKEN])

    def test_ordinary_text_stays_on_the_default_profile(self) -> None:
        mission = _mission(title=ORDER_TEXT, body=ORDER_TEXT)
        _adapter, fake = self._adapter()
        result = _adapter.execute(_request(mission))
        route = fake.tasks[0].author.route  # type: ignore[attr-defined]
        self.assertEqual(route.profile, "default")
        self.assertIsNone(route.context)
        self.assertNotIn(DIFFICULT_MODEL, repr(result))

    def test_unknown_harness_does_not_start(self) -> None:
        mission = _mission(labels=(MISSION_GO_LABEL, "brain/harness-autre"))
        adapter, fake = self._adapter()
        with self.assertRaises(HarnessRefusedError) as caught:
            adapter.execute(_request(mission))
        self.assertNotIn(TOKEN, str(caught.exception))
        self.assertEqual(fake.calls, [])

    def test_known_label_replaces_the_default_before_start(self) -> None:
        mission = _mission(labels=(MISSION_GO_LABEL, "brain/harness-antigravity"))
        adapter, fake = self._adapter(known=frozenset({"cursor", "antigravity"}))
        with self.assertRaises(HarnessRefusedError) as caught:
            adapter.execute(_request(mission))
        self.assertEqual(caught.exception.motif, "configuration_absente")
        self.assertEqual(fake.calls, [])

    def test_unlimited_credit_does_not_ask_for_the_difficult_profile(self) -> None:
        mission = _mission(labels=(MISSION_GO_LABEL, DIFFICULTY_MARK))
        adapter, fake = self._adapter(credit_limited=False)
        adapter.execute(_request(mission))
        self.assertEqual(fake.tasks[0].author.route.profile, "default")  # type: ignore[attr-defined]

    def test_cancel_is_separate_from_execute(self) -> None:
        fake = FakeTransport()
        port = HarnessPort(fake)
        adapter = HarnessExecutionAdapter(fake, authorization=Authorization(TOKEN))
        adapter.execute(_request())
        runtime = Runtime(runtime_id="runtime-1", harness_id="cursor")
        cancelled = port.cancel(runtime)
        self.assertIs(cancelled.status, RuntimeStatus.CANCELLED)
        self.assertEqual(fake.calls, ["start", "query", "cancel"])

    def test_transport_failure_is_not_copied(self) -> None:
        fake = FakeTransport()
        fake.fail_start = True
        adapter = HarnessExecutionAdapter(fake, authorization=Authorization(TOKEN))
        with self.assertRaises(HarnessRefusedError) as caught:
            adapter.execute(_request())
        self.assertNotIn(TOKEN, str(caught.exception))
        self.assertIsNone(caught.exception.__cause__)
        self.assertEqual(fake.calls, ["start"])

    def test_opaque_runtime_rejects_a_host(self) -> None:
        with self.assertRaises(HarnessRefusedError):
            Runtime(runtime_id="tcp://interne/runtime", harness_id="cursor")


class TestOrchestratorInjection(unittest.TestCase):
    def test_the_orchestrator_accepts_the_adapter_unchanged(self) -> None:
        fake = FakeTransport()
        adapter = HarnessExecutionAdapter(fake, authorization=Authorization(TOKEN))
        forge = MemoryForge([
            _issue(
                6,
                (MISSION_GO_LABEL, DIFFICULTY_MARK),
                body=f"### OBJECTIF\n{ORDER_TEXT}\n### FINI QUAND\ntermine\n### JAMAIS\nrien\n" + _FICHE,
            )
        ])
        orchestrateur = Orchestrateur(
            repository=REPO,
            forge=forge,
            adapter=adapter,
            clock=FixedClock(),
        )
        with patch.object(time, "sleep", side_effect=AssertionError("attente")):
            orchestrateur.tick()
            result = orchestrateur.tick()
        self.assertTrue(result.started)
        self.assertEqual(result.active.issue.number, 6)  # type: ignore[union-attr]
        self.assertEqual(fake.calls, ["start", "query"])
        self.assertEqual(fake.tasks[0].author.route.profile, DIFFICULT_MODEL)  # type: ignore[attr-defined]
        self.assertNotIn(DIFFICULT_MODEL, repr(result.execution))
        self.assertNotIn(TOKEN, repr(result))
        self.assertFalse(result.merges)
        self.assertFalse(result.deploys)
        self.assertFalse(result.comments)
        self.assertFalse(result.closes_issue)

    def test_unknown_harness_does_not_activate_a_mission(self) -> None:
        class _Journal:
            def __init__(self) -> None:
                self.saved: list[dict[str, object]] = []

            def load_open_loop(self) -> None:
                return None

            def save_open_loop(self, payload: dict[str, object]) -> None:
                self.saved.append(dict(payload))

        fake = FakeTransport()
        journal = _Journal()
        adapter = HarnessExecutionAdapter(fake, authorization=Authorization(TOKEN))
        forge = MemoryForge([_issue(2, (MISSION_GO_LABEL, "brain/harness-autre"))])
        orchestrateur = Orchestrateur(
            repository=REPO,
            forge=forge,
            adapter=adapter,
            clock=FixedClock(),
            journal=journal,
        )
        started = orchestrateur.tick()
        executed = orchestrateur.tick()
        result = executed.execution
        self.assertIs(started.phase, LoopPhase.AUTHORIZATION)
        self.assertIsNotNone(result)
        assert result is not None  # nosec B101 # assertion de test
        self.assertIs(result.status, ExecutionStatus.FAILED)
        self.assertFalse(result.executed)
        self.assertEqual(result.verifications, ())
        self.assertNotIn(TOKEN, result.summary)
        self.assertNotIn("https://", result.summary)
        self.assertNotIn("example.invalid", result.summary)
        self.assertFalse(executed.closes_issue)
        self.assertEqual(fake.calls, [])
        verified = orchestrateur.tick()
        closed = orchestrateur.tick()
        self.assertIs(verified.phase, LoopPhase.VERIFICATION)
        self.assertIs(closed.phase, LoopPhase.CLOSURE)
        self.assertFalse(closed.closes_issue)
        self.assertIs(journal.saved[-1]["finished"], True)
        self.assertIs(journal.saved[-1]["verification_passed"], False)
        self.assertIsNone(orchestrateur.active_mission)
        self.assertEqual(fake.calls, [])

    def test_another_adapter_error_still_stops_the_tick(self) -> None:
        class _Failing:
            def execute(self, request: object) -> object:
                del request
                raise RuntimeError("panne")

        orchestrateur = Orchestrateur(
            repository=REPO,
            forge=MemoryForge([_issue(2, (MISSION_GO_LABEL,))]),
            adapter=_Failing(),
            clock=FixedClock(),
        )
        orchestrateur.tick()
        with self.assertRaises(InvalidOrchestrateurError) as caught:
            orchestrateur.tick()
        self.assertEqual(
            str(caught.exception),
            "L'adaptateur n'a pas pu exécuter la mission.",
        )
        active = orchestrateur.active_mission
        self.assertIsNotNone(active)
        assert active is not None  # nosec B101 # assertion de test
        self.assertEqual(active.issue.number, 2)

    def test_creating_then_running_keeps_the_same_loop(self) -> None:
        class _Journal:
            def __init__(self) -> None:
                self.saved: list[dict[str, object]] = []

            def load_open_loop(self) -> None:
                return None

            def save_open_loop(self, payload: dict[str, object]) -> None:
                self.saved.append(dict(payload))

        seen: list[tuple[str, str]] = []
        script = ["CREATING", "RUNNING"]

        def opener(http_request: urllib.request.Request) -> _Body:
            seen.append((http_request.get_method(), http_request.full_url))
            if http_request.get_method() == "POST":
                return _Body(b'{"id":"passage-9"}')
            name = script.pop(0)
            body = json.dumps({"id": "passage-9", "status": name}).encode("utf-8")
            return _Body(body)

        journal = _Journal()
        adapter = HarnessExecutionAdapter(
            CursorTransport(
                repository="Ax-404/brain-core-pro",
                opener=opener,
                environ={"CURSOR_API_KEY": "jeton-factice-runtime"},
            ),
            authorization=Authorization("jeton-factice-runtime"),
        )
        orchestrateur = Orchestrateur(
            repository=REPO,
            forge=MemoryForge([_issue(8, (MISSION_GO_LABEL,))]),
            adapter=adapter,
            clock=FixedClock(),
            journal=journal,
        )
        with patch.object(time, "sleep", side_effect=AssertionError("attente")):
            opened = orchestrateur.tick()
            self.assertEqual(seen, [])
            creating = orchestrateur.tick()
            running = orchestrateur.tick()
        self.assertIs(opened.phase, LoopPhase.AUTHORIZATION)
        self.assertIs(creating.phase, LoopPhase.EXECUTION)
        self.assertIsNone(creating.execution)
        self.assertFalse(creating.started)
        self.assertIs(running.phase, LoopPhase.EXECUTION)
        self.assertIsNone(running.execution)
        creating_active = creating.active
        running_active = running.active
        self.assertIsNotNone(creating_active)
        self.assertIsNotNone(running_active)
        assert creating_active is not None  # nosec B101 # assertion de test
        assert running_active is not None  # nosec B101 # assertion de test
        self.assertEqual(creating_active.issue.number, 8)
        self.assertEqual(running_active.issue.number, 8)
        self.assertEqual(
            seen,
            [
                ("POST", "https://api.cursor.com/v0/agents"),
                ("GET", "https://api.cursor.com/v0/agents/passage-9"),
                ("GET", "https://api.cursor.com/v0/agents/passage-9"),
            ],
        )
        self.assertEqual(journal.saved[-1]["runtime_id"], "passage-9")
        self.assertEqual(journal.saved[-2]["runtime_id"], "passage-9")
        self.assertIs(journal.saved[-1]["finished"], False)
        self.assertNotIn("followup", "".join(url for _method, url in seen))

    def test_a_stopped_task_is_not_left_open(self) -> None:
        fake = FakeTransport(RuntimeStatus.CANCELLED)
        adapter = HarnessExecutionAdapter(fake, authorization=Authorization(TOKEN))
        result = adapter.execute(_request())
        self.assertFalse(result.in_progress)
        self.assertEqual(result.summary, "La tâche a été arrêtée.")
        self.assertNotIn("en cours", result.summary)
        self.assertNotIn("n'a pas terminé", result.summary)
        running = FakeTransport(RuntimeStatus.RUNNING)
        running_adapter = HarnessExecutionAdapter(running, authorization=Authorization(TOKEN))
        pending = running_adapter.execute(_request())
        self.assertTrue(pending.in_progress)
        self.assertEqual(pending.runtime_id, "runtime-1")
        reread = running_adapter.query_runtime(_request(), "runtime-1")
        self.assertTrue(reread.in_progress)
        self.assertEqual(running.calls, ["start", "query", "query"])


class _Body:
    def __init__(self, payload: bytes) -> None:
        self._payload = payload

    def read(self) -> bytes:
        return self._payload

    def close(self) -> None:
        return None


def _task() -> Task:
    return Task(
        harness_id="cursor",
        issue_number=4,
        branch="mission/4",
        base_branch="main",
        title="Titre public",
        body="### OBJECTIF\nTexte public.\n### FINI QUAND\ntermine\n### JAMAIS\nrien\n" + _FICHE,
        author=AuthorAssignment(route=AuthorRoute(profile="default")),
        reviewer=ReviewerAssignment(),
    )


class TestCursorTransport(unittest.TestCase):
    def test_create_sends_text_and_repository_without_opening_a_connection(self) -> None:
        captured: list[urllib.request.Request] = []
        key = "jeton-factice-runtime"
        basic = base64.b64encode(f"{key}:".encode("utf-8")).decode("ascii")

        def opener(http_request: urllib.request.Request) -> _Body:
            captured.append(http_request)
            return _Body(b'{"id":"passage-4","status":"CREATING"}')

        def blocked(*args: object, **kwargs: object) -> object:
            del args, kwargs
            raise AssertionError("connexion")

        transport = CursorTransport(
            repository="Ax-404/brain-core-pro",
            opener=opener,
            environ={"CURSOR_API_KEY": key},
        )
        original = urllib.request.urlopen
        urllib.request.urlopen = blocked  # type: ignore[assignment]
        try:
            runtime = transport.start(_task(), Authorization(key))
        finally:
            urllib.request.urlopen = original
        self.assertEqual(runtime.runtime_id, "passage-4")
        sent = captured[0]
        self.assertEqual(sent.get_method(), "POST")
        self.assertEqual(sent.full_url, "https://api.cursor.com/v0/agents")
        self.assertEqual(sent.get_header("Authorization"), f"Basic {basic}")
        body = json.loads(sent.data.decode("utf-8"))  # type: ignore[union-attr]
        self.assertEqual(
            body["prompt"]["text"],
            "Oui chef\n\n"
            "Reformule l'objectif, le critère de fin et les interdits avant de coder.\n\n"
            "### OBJECTIF\nTexte public.\n"
            "### FINI QUAND\ntermine\n"
            "### JAMAIS\nrien\n"
            "### CRITÈRES D'ACCEPTATION\nun critère\n"
            "### FICHIERS CONCERNÉS\npaquet/exemple.py\n"
            "### HORS PÉRIMÈTRE\nhors de ce lot\n"
            "### TESTS ATTENDUS\npytest du lot",
        )
        self.assertNotIn("Titre public", body["prompt"]["text"])
        self.assertEqual(body["model"], "grok-4.7")
        self.assertNotEqual(body["model"], "default")
        raw = sent.data
        self.assertIsInstance(raw, bytes)
        assert isinstance(raw, bytes)  # nosec B101 # assertion de test
        self.assertNotIn(key, raw.decode("utf-8"))
        self.assertEqual(
            body["source"]["repository"],
            "https://github.com/Ax-404/brain-core-pro",
        )
        self.assertEqual(
            body["source"]["repository"].removeprefix("https://github.com/"),
            "Ax-404/brain-core-pro",
        )
        self.assertNotIn(key, repr(transport))
        self.assertNotIn(basic, repr(transport))
        self.assertNotIn(key, repr(Authorization(key)))
        self.assertIn("Ax-404/brain-core-pro", repr(transport))
        self.assertNotIn("https://github.com", repr(transport))

    def test_creation_body_sends_the_public_address_without_a_connection(self) -> None:
        captured: list[bytes] = []

        def opener(http_request: urllib.request.Request) -> _Body:
            data = http_request.data
            self.assertIsInstance(data, bytes)
            assert isinstance(data, bytes)  # nosec B101 # assertion de test
            captured.append(data)
            return _Body(b'{"id":"passage-4","status":"CREATING"}')

        transport = CursorTransport(
            repository="Ax-404/brain-core-pro",
            opener=opener,
            environ={"CURSOR_API_KEY": "jeton-factice-runtime"},
        )
        with patch.object(
            urllib.request,
            "urlopen",
            side_effect=AssertionError("connexion"),
        ):
            runtime = transport.start(_task(), Authorization("jeton-factice-runtime"))
        self.assertEqual(runtime.runtime_id, "passage-4")
        body = json.loads(captured[0].decode("utf-8"))
        self.assertEqual(body["model"], "grok-4.7")
        self.assertNotEqual(body["model"], "default")
        self.assertNotIn("jeton-factice-runtime", captured[0].decode("utf-8"))
        self.assertEqual(
            body["source"]["repository"],
            "https://github.com/Ax-404/brain-core-pro",
        )
        self.assertEqual(
            body["source"]["repository"].removeprefix("https://github.com/"),
            "Ax-404/brain-core-pro",
        )

        def blocked(_request: urllib.request.Request) -> _Body:
            raise AssertionError("appel")

        for reference in (
            "https://github.com/Ax-404/brain-core-pro",
            "Ax-404@brain",
            "Ax-404\\depot",
            "Ax 404/brain",
        ):
            with self.subTest(reference=reference):
                with self.assertRaises(HarnessRefusedError):
                    CursorTransport(
                        repository=reference,
                        opener=blocked,
                        environ={"CURSOR_API_KEY": "jeton-factice-runtime"},
                    )
        for reference in ("brain-core-pro", "Ax-404/brain/core", "Ax-404/"):
            with self.subTest(reference=reference):
                refused = CursorTransport(
                    repository=reference,
                    opener=blocked,
                    environ={"CURSOR_API_KEY": "jeton-factice-runtime"},
                )
                with self.assertRaises(HarnessRefusedError):
                    refused.start(_task(), Authorization("jeton-factice-runtime"))

    def test_known_follow_up_is_a_follow_up(self) -> None:
        captured: list[str] = []
        bodies: list[bytes] = []

        def opener(http_request: urllib.request.Request) -> _Body:
            captured.append(http_request.full_url)
            if isinstance(http_request.data, bytes):
                bodies.append(http_request.data)
            return _Body(b'{"id":"passage-4"}')

        transport = CursorTransport(
            repository="Ax-404/brain-core-pro",
            suivi="passage-4",
            opener=opener,
            environ={"CURSOR_API_KEY": "jeton-factice-runtime"},
        )
        runtime = transport.start(_task(), Authorization("jeton-factice-runtime"))
        self.assertEqual(runtime.runtime_id, "passage-4")
        self.assertEqual(captured, ["https://api.cursor.com/v0/agents/passage-4/followup"])
        sent = json.loads(bodies[0].decode("utf-8"))
        self.assertNotIn("repository", sent)
        self.assertNotIn("model", sent)
        self.assertNotIn("https://github.com", bodies[0].decode("utf-8"))

    def test_query_reads_the_passage_and_cancel_exists(self) -> None:
        seen: list[tuple[str, str]] = []

        def opener(http_request: urllib.request.Request) -> _Body:
            seen.append((http_request.get_method(), http_request.full_url))
            if http_request.get_method() == "GET":
                return _Body(b'{"id":"passage-4","status":"FINISHED"}')
            return _Body(b"{}")

        transport = CursorTransport(
            repository="Ax-404/brain-core-pro",
            opener=opener,
            environ={"CURSOR_API_KEY": "jeton-factice-runtime"},
        )
        runtime = Runtime(runtime_id="passage-4", harness_id="cursor")
        result = transport.query(runtime)
        cancelled = transport.cancel(runtime)
        self.assertIs(result.status, RuntimeStatus.SUCCEEDED)
        self.assertIs(cancelled.status, RuntimeStatus.CANCELLED)
        self.assertEqual(
            seen,
            [
                ("GET", "https://api.cursor.com/v0/agents/passage-4"),
                ("POST", "https://api.cursor.com/v0/agents/passage-4/stop"),
            ],
        )

    def test_running_passage_stays_in_progress(self) -> None:
        transport = CursorTransport(
            repository="Ax-404/brain-core-pro",
            opener=lambda _request: _Body(b'{"status":"RUNNING"}'),
            environ={"CURSOR_API_KEY": "jeton-factice-runtime"},
        )
        result = transport.query(Runtime(runtime_id="passage-4", harness_id="cursor"))
        self.assertIs(result.status, RuntimeStatus.RUNNING)

    def test_terminal_statuses_stay_distinct(self) -> None:
        expected = {
            "FINISHED": RuntimeStatus.SUCCEEDED,
            "FAILED": RuntimeStatus.FAILED,
            "ERROR": RuntimeStatus.FAILED,
            "CANCELLED": RuntimeStatus.CANCELLED,
            "CANCELED": RuntimeStatus.CANCELLED,
            "STOPPED": RuntimeStatus.CANCELLED,
            "CREATING": RuntimeStatus.RUNNING,
            "RUNNING": RuntimeStatus.RUNNING,
        }
        for name, status in expected.items():
            payload = json.dumps({"id": "passage-4", "status": name}).encode("utf-8")
            transport = CursorTransport(
                repository="Ax-404/brain-core-pro",
                opener=lambda _request, body=payload: _Body(body),
                environ={"CURSOR_API_KEY": "jeton-factice-runtime"},
            )
            result = transport.query(Runtime(runtime_id="passage-4", harness_id="cursor"))
            self.assertIs(result.status, status, msg=name)

    def test_other_error_hides_the_key_and_its_basic_form(self) -> None:
        key = "jeton-factice-runtime"
        basic = base64.b64encode(f"{key}:".encode("utf-8")).decode("ascii")

        def opener(http_request: urllib.request.Request) -> object:
            del http_request
            raise OSError(f"panne {key} {basic}")

        transport = CursorTransport(
            repository="Ax-404/brain-core-pro",
            opener=opener,
            environ={"CURSOR_API_KEY": key},
        )
        with self.assertRaises(HarnessRefusedError) as caught:
            transport.query(Runtime(runtime_id="passage-4", harness_id="cursor"))
        self.assertNotIn(key, str(caught.exception))
        self.assertNotIn(basic, str(caught.exception))
        self.assertIsNone(caught.exception.__cause__)

    def test_source_does_not_name_another_forge_or_a_private_key(self) -> None:
        source = (HARNESS_DIR / "transport.py").read_text(encoding="utf-8")
        self.assertNotIn("BRAIN_CURSOR_", source)
        self.assertNotIn("gitea", source.lower())
        self.assertNotIn("webhook", source.lower())
        self.assertIn("CURSOR_API_KEY", source)


class TestHarnessBoundaries(unittest.TestCase):
    def test_sources_stay_on_the_contract_and_the_harness(self) -> None:
        allowed = {
            "__future__",
            "dataclasses",
            "enum",
            "brain_core.contracts",
            "brain_core.harnais.adapter",
            "brain_core.harnais.brief",
            "brain_core.harnais.errors",
            "brain_core.harnais.port",
            "brain_core.harnais.routing",
            "brain_core.harnais.transport",
            "brain_core.harnais.transports_injectes",
        }
        transport_allowed = allowed | {
            "base64",
            "collections.abc",
            "json",
            "os",
            "typing",
            "urllib.error",
            "urllib.parse",
            "urllib.request",
        }
        forbidden = ("socket", "http.server", "subprocess", "webhook", "sleep")
        python_files = sorted(HARNESS_DIR.glob("*.py"))
        self.assertGreaterEqual(len(python_files), 5)
        adapter_source = (HARNESS_DIR / "adapter.py").read_text(encoding="utf-8")
        self.assertNotIn(DIFFICULT_MODEL, adapter_source)
        for path in python_files:
            content = path.read_text(encoding="utf-8")
            lowered = content.lower()
            for snippet in forbidden:
                self.assertNotIn(snippet, lowered, msg=path.name)
            if path.name != "transport.py":
                self.assertNotIn("urllib", lowered, msg=path.name)
            permitted = transport_allowed if path.name == "transport.py" else allowed
            tree = ast.parse(content)
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    modules = [alias.name for alias in node.names]
                elif isinstance(node, ast.ImportFrom):
                    modules = [node.module or ""]
                else:
                    modules = []
                for module in modules:
                    self.assertIn(module, permitted, msg=module)
                    self.assertFalse(module.startswith("brain_core.forge"))
                    self.assertFalse(module.startswith("brain_core.lecture"))
                    self.assertFalse(module.startswith("brain_core.orchestrateur"))

    def test_durable_fact_and_document(self) -> None:
        text = FAITS_PATH.read_text(encoding="utf-8")
        self.assertIn("`brain_core.orchestrateur`", text)
        self.assertIn("`brain_core.harnais`", text)
        self.assertIn("harnais_par_defaut", text)
        self.assertIn("`brain/difficile`", text)
        self.assertIn("le relecteur n'a pas le modèle de l'auteur", text)
        self.assertIn("- Brief :", text)
        self.assertIn("`### OBJECTIF`", text)
        self.assertIn("- Sécurité : le verdict traite chaque point", text)
        self.assertEqual(
            list(brain_core.__all__),
            [
                "autonomy",
                "contracts",
                "forge",
                "harnais",
                "lecture",
                "orchestrateur",
                "persistence",
            ],
        )
        document = DOC_PATH.read_text(encoding="utf-8")
        self.assertIn("start", document)
        self.assertIn("query", document)
        self.assertIn(DIFFICULT_MODEL, document)
        self.assertNotIn("http://", document)
        self.assertNotIn("https://", document)


if __name__ == "__main__":
    unittest.main()
