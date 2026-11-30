"""Trace de routage hors réseau. Le harnais ne démarre pas."""

from __future__ import annotations

import ast
import unittest
from pathlib import Path
from typing import Any
from unittest.mock import patch

from brain_core.autonomy import AutonomyLevel, parse_policy
from brain_core.harnais.routing import DIFFICULTY_MARK, author_route
from brain_core.routage import record_routing_trace


ROOT = Path(__file__).resolve().parents[1]
REPO = "example.invalid/org/projet"
POLICY_PATH = ROOT / "docs" / "politique-autonomie.yml"
ROUTE_PATH = ROOT / "docs" / "routage-runtime.yml"


def _policy() -> str:
    return POLICY_PATH.read_text(encoding="utf-8")


class _RecordingCursor:
    def __init__(self, conn: _RecordingConnection) -> None:
        self._conn = conn

    def execute(self, query: str, params: Any = None) -> None:
        self._conn.queries.append((query, params))

    def fetchone(self) -> None:
        return None

    def fetchall(self) -> list[tuple[Any, ...]]:
        return []

    def close(self) -> None:
        return None


class _RecordingConnection:
    def __init__(self) -> None:
        self.queries: list[tuple[str, Any]] = []

    def cursor(self) -> _RecordingCursor:
        return _RecordingCursor(self)

    def commit(self) -> None:
        return None

    def rollback(self) -> None:
        return None

    def close(self) -> None:
        return None


class TestRoutingTrace(unittest.TestCase):
    def test_ordinary_choice_keeps_the_trace_without_a_database(self) -> None:
        policy = parse_policy(_policy())
        self.assertIs(policy.level_for("code"), AutonomyLevel.A0)
        self.assertIn("harnais_par_defaut: cursor", ROUTE_PATH.read_text(encoding="utf-8"))
        with patch("brain_core.routage.PostgresRepository", side_effect=AssertionError("base")):
            decision = record_routing_trace(
                labels=("brain/mission-go",),
                credit_limited=False,
                choice="default",
                reviewer_model="relecteur",
                policy=policy,
                repository=REPO,
                issue_number=4,
            )
        proposal = author_route(("brain/mission-go",), credit_limited=False).profile
        self.assertEqual(decision.proposal, proposal)
        self.assertEqual(decision.choice, "default")
        self.assertEqual(decision.gap, "")
        self.assertTrue(decision.accepted)
        self.assertFalse(decision.recorded)
        self.assertNotEqual(decision.reviewer_model, decision.author_model)

    def test_gap_without_reason_and_risky_choice_are_refused(self) -> None:
        gap = record_routing_trace(
            labels=("brain/mission-go",),
            credit_limited=False,
            choice="grok-4.7",
            reviewer_model="relecteur",
            reason="",
            explicit_validation=True,
            policy=_policy(),
        )
        self.assertFalse(gap.accepted)
        self.assertFalse(gap.recorded)
        self.assertEqual(gap.gap, "choix-different")
        self.assertEqual(gap.proposal, "default")

        risky = record_routing_trace(
            labels=("brain/mission-go", DIFFICULTY_MARK),
            credit_limited=True,
            choice="grok-4.7",
            reviewer_model="relecteur",
            explicit_validation=False,
            policy=_policy(),
        )
        self.assertEqual(risky.proposal, "grok-4.7")
        self.assertEqual(risky.gap, "")
        self.assertFalse(risky.accepted)
        self.assertFalse(risky.recorded)

        accepted = record_routing_trace(
            labels=("brain/mission-go",),
            credit_limited=False,
            choice="grok-4.7",
            reviewer_model="relecteur",
            reason="Le propriétaire a validé l'écart.",
            explicit_validation=True,
            policy=_policy(),
        )
        self.assertTrue(accepted.accepted)
        self.assertEqual(accepted.gap, "choix-different")
        self.assertNotEqual(accepted.reviewer_model, accepted.author_model)

    def test_same_model_ignores_case_and_records_nothing(self) -> None:
        connection = _RecordingConnection()
        for reviewer in ("Default", "DEFAULT"):
            decision = record_routing_trace(
                labels=("brain/mission-go",),
                credit_limited=False,
                choice="default",
                reviewer_model=reviewer,
                explicit_validation=True,
                policy=_policy(),
                connection=connection,
                repository=REPO,
                issue_number=4,
            )
            self.assertFalse(decision.accepted)
            self.assertFalse(decision.recorded)
            self.assertEqual(decision.author_model, "default")
            self.assertEqual(decision.reviewer_model, reviewer)
        difficult = record_routing_trace(
            labels=("brain/mission-go", DIFFICULTY_MARK),
            credit_limited=True,
            choice="grok-4.7",
            reviewer_model="Grok-4.7",
            explicit_validation=True,
            policy=_policy(),
            connection=connection,
            repository=REPO,
            issue_number=4,
        )
        self.assertFalse(difficult.accepted)
        self.assertFalse(difficult.recorded)
        self.assertEqual(difficult.author_model, "grok-4.7")
        self.assertEqual(difficult.reviewer_model, "Grok-4.7")
        self.assertEqual(connection.queries, [])
        self.assertIn("example.invalid", REPO)
        sql = (ROOT / "src/brain_core/persistence/sql/0005_routing_trace.up.sql").read_text(
            encoding="utf-8"
        )
        self.assertIn("lower(reviewer_model) <> lower(author_model)", sql)
        self.assertIn("lower(reviewer_model) <> lower(proposal)", sql)

    def test_same_model_or_unreadable_policy_is_refused_and_cannot_be_disabled(self) -> None:
        same = record_routing_trace(
            labels=("brain/mission-go",),
            credit_limited=False,
            choice="default",
            reviewer_model="default",
            explicit_validation=True,
            policy="approve: A2\n",
        )
        self.assertFalse(same.accepted)
        self.assertFalse(same.recorded)
        self.assertEqual(same.author_model, "default")
        self.assertEqual(same.reviewer_model, "default")

        with patch("brain_core.routage.PostgresRepository", side_effect=AssertionError("base")):
            unread = record_routing_trace(
                labels=("brain/mission-go",),
                credit_limited=False,
                choice="default",
                reviewer_model="relecteur",
                explicit_validation=True,
                policy="meme_modele: true\n",
                connection=object(),  # type: ignore[arg-type]
            )
        self.assertFalse(unread.accepted)
        self.assertFalse(unread.recorded)

    def test_connection_records_the_trace_without_a_secret(self) -> None:
        connection = _RecordingConnection()
        decision = record_routing_trace(
            labels=("brain/mission-go",),
            credit_limited=False,
            choice="default",
            reviewer_model="relecteur",
            policy=_policy(),
            connection=connection,
            repository=REPO,
            issue_number=4,
        )
        self.assertTrue(decision.accepted)
        self.assertTrue(decision.recorded)
        inserted = [query for query, _params in connection.queries if "INSERT INTO routing_traces" in query]
        self.assertEqual(len(inserted), 1)
        _query, params = connection.queries[-1]
        self.assertIn(REPO, params)
        self.assertNotIn("jeton", " ".join(str(item) for item in params))
        self.assertNotIn("://", " ".join(str(item) for item in params))

    def test_sources_do_not_start_the_harness_or_import_a_private_client(self) -> None:
        path = ROOT / "src" / "brain_core" / "routage.py"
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
        self.assertNotIn("adapter", joined)
        self.assertNotIn("transport", joined)
        self.assertNotIn("urllib", joined)
        self.assertNotIn("open_connection", content)
        self.assertNotIn("webhook", content.lower())
        self.assertNotIn("socket", content)
        policy = _policy()
        for line in (
            "issue: A0",
            "code: A0",
            "approve: A0",
            "merge: A0",
            "deploy: A0",
            "policy_change: A0",
            "scope_change: A0",
            "mission_launch: A0",
        ):
            self.assertIn(line, policy)


if __name__ == "__main__":
    unittest.main()
