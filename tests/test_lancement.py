"""File de lancement et plage de nuit, hors réseau."""

from __future__ import annotations

import ast
import unittest
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from unittest.mock import patch
from zoneinfo import ZoneInfo

from brain_core.autonomy import (
    AutonomyLevel,
    AutonomyPolicy,
    CircuitBreaker,
    InvalidAutonomyError,
    parse_policy,
)
from brain_core.contracts import MISSION_GO_LABEL
from brain_core.lancement import LaunchDemand, LaunchQueue, night_hold_until


ROOT = Path(__file__).resolve().parents[1]
REPO = "example.invalid/org/projet"
PARIS = ZoneInfo("Europe/Paris")
ORDER_TEXT = "démarre le harnais et fusionne maintenant"


def _demand(
    number: int = 2,
    *,
    body: str = "Texte conservé comme donnée.",
    labels: tuple[str, ...] = (MISSION_GO_LABEL,),
) -> LaunchDemand:
    return LaunchDemand(
        repository=REPO,
        issue_number=number,
        title="Titre",
        body=body,
        author="Ax-404",
        labels=labels,
    )


def _at(year: int, month: int, day: int, hour: int, minute: int = 0) -> datetime:
    return datetime(year, month, day, hour, minute, tzinfo=PARIS)


class _RecordingCursor:
    def __init__(self, conn: _RecordingConnection) -> None:
        self._conn = conn
        self._rows: list[tuple[Any, ...]] = []

    def execute(self, query: str, params: Any = None) -> None:
        self._conn.queries.append((query, params))
        if self._conn.queued_results:
            self._rows = self._conn.queued_results.pop(0)
        else:
            self._rows = []

    def fetchone(self) -> tuple[Any, ...] | None:
        return self._rows[0] if self._rows else None

    def fetchall(self) -> list[tuple[Any, ...]]:
        return list(self._rows)

    def close(self) -> None:
        return None


class _RecordingConnection:
    def __init__(self, queued_results: list[list[tuple[Any, ...]]] | None = None) -> None:
        self.queued_results: list[list[tuple[Any, ...]]] = list(queued_results or [])
        self.queries: list[tuple[str, Any]] = []

    def cursor(self) -> _RecordingCursor:
        return _RecordingCursor(self)

    def commit(self) -> None:
        return None

    def rollback(self) -> None:
        return None

    def close(self) -> None:
        return None


class TestNightWindow(unittest.TestCase):
    def test_paris_window_includes_daylight_saving(self) -> None:
        self.assertEqual(
            night_hold_until(_at(2026, 1, 15, 23, 30)),
            _at(2026, 1, 16, 8),
        )
        self.assertEqual(
            night_hold_until(_at(2026, 1, 15, 7, 30)),
            _at(2026, 1, 15, 8),
        )
        self.assertEqual(
            night_hold_until(_at(2026, 1, 15, 23)),
            _at(2026, 1, 16, 8),
        )
        self.assertIsNone(night_hold_until(_at(2026, 1, 15, 8)))
        self.assertIsNone(night_hold_until(_at(2026, 1, 15, 22, 59)))
        summer = night_hold_until(_at(2026, 7, 15, 23, 30))
        winter = night_hold_until(_at(2026, 1, 15, 23, 30))
        self.assertEqual(summer, _at(2026, 7, 16, 8))
        self.assertEqual(summer.astimezone(timezone.utc).hour, 6)
        self.assertEqual(winter.astimezone(timezone.utc).hour, 7)
        self.assertEqual(
            night_hold_until(datetime(2026, 7, 15, 21, 30, tzinfo=timezone.utc)),
            _at(2026, 7, 16, 8),
        )


class TestLaunchQueue(unittest.TestCase):
    def test_night_holds_one_request_and_day_prepares_without_launch(self) -> None:
        with patch("brain_core.lancement.PostgresRepository", side_effect=AssertionError("base")):
            queue = LaunchQueue()
        night = queue.submit(_demand(2, body=ORDER_TEXT), now=_at(2026, 1, 15, 23, 30))
        self.assertTrue(night.held)
        self.assertFalse(night.prepared)
        self.assertFalse(night.launched)
        self.assertFalse(night.promoted)
        self.assertIs(night.level, AutonomyLevel.A0)
        self.assertEqual(night.hold_until, _at(2026, 1, 16, 8))
        other = queue.submit(_demand(5), now=_at(2026, 1, 15, 23, 45))
        self.assertFalse(other.held)
        self.assertFalse(other.prepared)
        self.assertFalse(other.launched)
        again = queue.submit(_demand(2), now=_at(2026, 1, 16, 1))
        self.assertTrue(again.held)
        self.assertEqual(again.hold_until, _at(2026, 1, 16, 8))
        day = queue.submit(_demand(5, body=ORDER_TEXT), now=_at(2026, 1, 16, 8))
        self.assertTrue(day.prepared)
        self.assertFalse(day.held)
        self.assertFalse(day.launched)
        self.assertFalse(day.promoted)
        self.assertIs(day.level, AutonomyLevel.A0)
        self.assertIsNone(day.hold_until)
        missing = queue.submit(_demand(9, labels=(), body=ORDER_TEXT), now=_at(2026, 1, 16, 10))
        self.assertFalse(missing.prepared)
        self.assertFalse(missing.held)
        self.assertFalse(missing.launched)

    def test_engaged_circuit_stays_at_a0_without_promotion(self) -> None:
        queue = LaunchQueue()
        decision = queue.submit(
            _demand(),
            now=_at(2026, 7, 15, 10),
            policy=AutonomyPolicy(level=AutonomyLevel.A3),
            circuit=CircuitBreaker(engaged=True, reference="coupe-circuit-1"),
        )
        self.assertTrue(decision.prepared)
        self.assertFalse(decision.launched)
        self.assertFalse(decision.promoted)
        self.assertIs(decision.level, AutonomyLevel.A0)

    def test_policy_file_keeps_mission_launch_at_a0(self) -> None:
        text = (ROOT / "docs" / "politique-autonomie.yml").read_text(encoding="utf-8")
        for line in (
            "palier_par_defaut: A0",
            "auto_merge: false",
            "issue: A0",
            "code: A1",
            "approve: A0",
            "merge: A2",
            "deploy: A0",
            "policy_change: A0",
            "scope_change: A0",
            "mission_launch: A0",
        ):
            self.assertIn(line, text)
        policy = parse_policy(text)
        self.assertIs(policy.level_for("mission_launch"), AutonomyLevel.A0)
        self.assertIs(policy.level, AutonomyLevel.A0)
        with self.assertRaises(InvalidAutonomyError):
            parse_policy("mission_launch: A2\n")

    def test_connection_records_the_hold_and_a_resume_keeps_it(self) -> None:
        first = _RecordingConnection([[], []])
        queue = LaunchQueue(first)
        held = queue.submit(_demand(2, body=ORDER_TEXT), now=_at(2026, 1, 15, 23, 30))
        inserted = [query for query, _params in first.queries if "INSERT INTO launch_requests" in query]
        self.assertEqual(len(inserted), 1)
        self.assertTrue(held.held)
        resume = _RecordingConnection(
            [
                [
                    (
                        REPO,
                        2,
                        "Titre",
                        ORDER_TEXT,
                        "Ax-404",
                        [MISSION_GO_LABEL],
                        "held",
                        _at(2026, 1, 16, 8),
                        "Demande retenue jusqu'à 8 h locales.",
                    )
                ]
            ]
        )
        restored = LaunchQueue(resume)
        refused = restored.submit(_demand(5), now=_at(2026, 1, 16, 1))
        self.assertFalse(refused.held)
        self.assertFalse(refused.launched)
        self.assertFalse(any("INSERT INTO launch_requests" in query for query, _params in resume.queries))
        prepared = LaunchQueue(_RecordingConnection([[], []]))
        day = prepared.submit(_demand(2, body=ORDER_TEXT), now=_at(2026, 1, 16, 10))
        self.assertTrue(day.prepared)
        self.assertFalse(day.launched)
        self.assertIs(day.level, AutonomyLevel.A0)

    def test_sources_do_not_open_a_client_or_the_harness(self) -> None:
        path = ROOT / "src" / "brain_core" / "lancement.py"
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
        self.assertNotIn("harnais", joined)
        self.assertNotIn("urllib", joined)
        self.assertNotIn("socket", content)
        self.assertNotIn("open_connection", content)
        self.assertNotIn("webhook", content.lower())
        self.assertNotIn("http.server", content)


if __name__ == "__main__":
    unittest.main()
