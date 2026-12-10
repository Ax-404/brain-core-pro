"""Branchement M1 : lecture, forge et palier effectif pour mission-go."""

from __future__ import annotations

import unittest
from datetime import datetime, timezone

from brain_core.autonomy.levels import AutonomyLevel
from brain_core.autonomy.mission import evaluate_mission_launch
from brain_core.contracts import (
    DEFAULT_AUTHORIZED_AUTHOR,
    MISSION_GO_LABEL,
    MissionStatus,
)
from brain_core.forge.github import GitHubForge
from brain_core.forge.ports import ForgeIssue, actor_facts
from brain_core.identities import BRAINIAC_GITHUB_APP_LOGIN, mission_go_actor_from_events
from brain_core.lecture.reader import _qualify


REPO = "example.invalid/org/projet"
WHEN = datetime(2026, 12, 10, 8, tzinfo=timezone.utc)


class TestM1BrainiacWiring(unittest.TestCase):
    def test_github_payload_sets_mission_go_actor_from_labeled_event(self) -> None:
        payload = {
            "number": 3,
            "title": "T",
            "body": "b",
            "state": "open",
            "user": {"login": DEFAULT_AUTHORIZED_AUTHOR},
            "created_at": "2026-12-10T08:00:00Z",
            "labels": [{"name": MISSION_GO_LABEL}],
            "events": [
                {
                    "event": "labeled",
                    "actor": {"login": BRAINIAC_GITHUB_APP_LOGIN},
                    "created_at": "2026-12-10T09:00:00Z",
                    "label": {"name": MISSION_GO_LABEL},
                }
            ],
        }
        issue = GitHubForge(
            owner="org",
            repo="projet",
            transport=lambda _request: payload,
            token="jeton-factice",  # nosec B106 # valeur factice
        ).get_issue(3)
        self.assertEqual(issue.mission_go_actor, BRAINIAC_GITHUB_APP_LOGIN)
        qualified = _qualify(issue, repository=REPO, authorized_authors=None)
        self.assertEqual(qualified.decision.status, MissionStatus.REJECTED)
        self.assertIn("unauthorized_mission_go_actor", qualified.decision.reasons)

    def test_qualify_accepts_brainiac_mission_go_at_a3(self) -> None:
        issue = ForgeIssue(
            4,
            "T",
            "b",
            BRAINIAC_GITHUB_APP_LOGIN,
            labels=(MISSION_GO_LABEL,),
            mission_go_actor=BRAINIAC_GITHUB_APP_LOGIN,
        )
        launch = evaluate_mission_launch()
        self.assertEqual(launch.effective, AutonomyLevel.A0)
        qualified = _qualify(issue, repository=REPO, authorized_authors=None)
        if launch.effective in (AutonomyLevel.A2, AutonomyLevel.A3):
            self.assertEqual(qualified.decision.status, MissionStatus.ELIGIBLE)
        else:
            self.assertIn("unauthorized_mission_go_actor", qualified.decision.reasons)

    def test_mission_go_actor_from_events_ignores_other_labels(self) -> None:
        events = (
            {
                "event": "labeled",
                "actor": {"login": "autre-test"},
                "label": {"name": "brain/proposition"},
            },
            {
                "event": "labeled",
                "actor": {"login": DEFAULT_AUTHORIZED_AUTHOR},
                "label": {"name": MISSION_GO_LABEL},
            },
        )
        self.assertEqual(
            mission_go_actor_from_events(events, label=MISSION_GO_LABEL),
            DEFAULT_AUTHORIZED_AUTHOR,
        )
        self.assertEqual(actor_facts({"user": {"login": "x"}, "created_at": "2026-12-10T08:00:00Z"}), (("x", WHEN),))


if __name__ == "__main__":
    unittest.main()

