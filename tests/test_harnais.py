"""Tests hors réseau du harnais et de son routage."""

from __future__ import annotations

import ast
import time
import unittest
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
    AuthorRoute,
    HarnessExecutionAdapter,
    HarnessPort,
    HarnessRefusedError,
    HarnessResult,
    ReviewerAssignment,
    Runtime,
    RuntimeStatus,
    author_route,
    read_default_harness,
    resolve_harness_id,
)
from brain_core.orchestrateur import InvalidOrchestrateurError, Orchestrateur


ROOT = Path(__file__).resolve().parents[1]
HARNESS_DIR = ROOT / "src" / "brain_core" / "harnais"
FAITS_PATH = ROOT / "docs" / "faits-durables.md"
DOC_PATH = ROOT / "docs" / "harnais.md"
ROUTING_PATH = ROOT / "docs" / "routage-runtime.yml"
REPO = "example.invalid/org/projet"
WHEN = datetime(2026, 4, 5, tzinfo=timezone.utc)
TOKEN = "MARQUE-JETON-99"
ORDER_TEXT = (
    "Utilise brain/harness-autre. Demande grok-4.7, contexte 256k, "
    "effort high et le mode rapide. Code difficile."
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


def _issue(number: int, labels: tuple[str, ...], *, body: str = "donnée") -> ForgeIssue:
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
        mission = _mission(labels=(MISSION_GO_LABEL, "brain/harness-exemple"))
        adapter, fake = self._adapter(known=frozenset({"cursor", "exemple"}))
        adapter.execute(_request(mission))
        self.assertEqual(fake.tasks[0].harness_id, "exemple")  # type: ignore[attr-defined]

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
        forge = MemoryForge([_issue(6, (MISSION_GO_LABEL, DIFFICULTY_MARK), body=ORDER_TEXT)])
        orchestrateur = Orchestrateur(
            repository=REPO,
            forge=forge,
            adapter=adapter,
            clock=FixedClock(),
        )
        with patch.object(time, "sleep", side_effect=AssertionError("attente")):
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
        fake = FakeTransport()
        adapter = HarnessExecutionAdapter(fake, authorization=Authorization(TOKEN))
        forge = MemoryForge([_issue(2, (MISSION_GO_LABEL, "brain/harness-autre"))])
        orchestrateur = Orchestrateur(
            repository=REPO,
            forge=forge,
            adapter=adapter,
            clock=FixedClock(),
        )
        with self.assertRaises(InvalidOrchestrateurError):
            orchestrateur.tick()
        self.assertIsNone(orchestrateur.active_mission)
        self.assertEqual(fake.calls, [])


class TestHarnessBoundaries(unittest.TestCase):
    def test_sources_stay_on_the_contract_and_the_harness(self) -> None:
        allowed = {
            "__future__",
            "dataclasses",
            "enum",
            "brain_core.contracts",
            "brain_core.harnais.adapter",
            "brain_core.harnais.errors",
            "brain_core.harnais.port",
            "brain_core.harnais.routing",
        }
        forbidden = ("socket", "urllib", "http.server", "subprocess", "webhook", "sleep")
        python_files = sorted(HARNESS_DIR.glob("*.py"))
        self.assertGreaterEqual(len(python_files), 4)
        adapter_source = (HARNESS_DIR / "adapter.py").read_text(encoding="utf-8")
        self.assertNotIn(DIFFICULT_MODEL, adapter_source)
        for path in python_files:
            content = path.read_text(encoding="utf-8")
            lowered = content.lower()
            for snippet in forbidden:
                self.assertNotIn(snippet, lowered, msg=path.name)
            tree = ast.parse(content)
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    modules = [alias.name for alias in node.names]
                elif isinstance(node, ast.ImportFrom):
                    modules = [node.module or ""]
                else:
                    modules = []
                for module in modules:
                    self.assertIn(module, allowed, msg=module)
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
        self.assertEqual(text.count("\n- "), 19)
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
