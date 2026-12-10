"""Branchement M1 : lecture, forge et palier effectif pour mission-go."""

from __future__ import annotations

import unittest
from datetime import datetime, timezone

from brain_core.autonomy.levels import AutonomyLevel
from brain_core.autonomy.mission import evaluate_mission_launch
from brain_core.contracts import (
    DEFAULT_AUTHORIZED_AUTHOR,
    MISSION_GO_LABEL,
    IssueRef,
    IssueSnapshot,
    MissionDecision,
    MissionStatus,
    evaluate_mission,
)
from brain_core.forge.github import GitHubForge, TransportRequest
from brain_core.forge.ports import ForgeIssue, actor_facts
from brain_core.identities import BRAINIAC_GITHUB_APP_LOGIN, mission_go_actor_from_events
from brain_core.lecture.reader import _qualify


REPO = "example.invalid/org/projet"
WHEN = datetime(2026, 12, 10, 8, tzinfo=timezone.utc)
_TOKEN = "jeton-factice"  # nosec B105 # valeur factice


def _issue_body(
    number: int,
    *,
    author: str = DEFAULT_AUTHORIZED_AUTHOR,
    labels: tuple[str, ...] = (MISSION_GO_LABEL,),
    events: list[object] | None = None,
) -> dict[str, object]:
    body: dict[str, object] = {
        "number": number,
        "title": "T",
        "body": "b",
        "state": "open",
        "user": {"login": author},
        "labels": [{"name": label} for label in labels],
    }
    if events is not None:
        body["events"] = events
    return body


def _labeled(login: str | None, *, label: str = MISSION_GO_LABEL) -> dict[str, object]:
    event: dict[str, object] = {
        "event": "labeled",
        "created_at": "2026-12-10T09:00:00Z",
        "label": {"name": label},
    }
    if login is not None:
        event["actor"] = {"login": login}
    return event


class _TimelineTransport:
    """Transport factice : l'issue et sa chronologie sont deux réponses distinctes."""

    def __init__(
        self,
        issues: dict[int, dict[str, object]],
        timelines: dict[int, list[object]],
    ) -> None:
        self.issues = issues
        self.timelines = timelines
        self.paths: list[str] = []

    def __call__(self, request: TransportRequest) -> object:
        self.paths.append(request.path)
        if request.path.endswith("/timeline"):
            number = int(request.path.rstrip("/").split("/")[-2])
            return list(self.timelines[number])
        if request.path.endswith("/issues"):
            return [self.issues[number] for number in sorted(self.issues)]
        number = int(request.path.rstrip("/").split("/")[-1])
        return self.issues[number]


def _forge(
    issues: dict[int, dict[str, object]],
    timelines: dict[int, list[object]],
) -> tuple[GitHubForge, _TimelineTransport]:
    transport = _TimelineTransport(issues, timelines)
    forge = GitHubForge(
        owner="org",
        repo="projet",
        transport=transport,
        token=_TOKEN,
    )
    return forge, transport


def _decision(issue: ForgeIssue, effective: AutonomyLevel | None) -> MissionDecision:
    return evaluate_mission(
        IssueSnapshot(
            ref=IssueRef(repository=REPO, number=issue.number),
            title=issue.title,
            body=issue.body,
            author=issue.author,
            state=issue.state,
            labels=issue.labels,
            mission_go_actor=issue.mission_go_actor,
            effective_autonomy=effective,
        )
    )


class TestM1BrainiacWiring(unittest.TestCase):
    def test_get_issue_reads_timeline_and_refuses_brainiac_at_a0(self) -> None:
        embedded = [_labeled(DEFAULT_AUTHORIZED_AUTHOR)]
        forge, transport = _forge(
            {3: _issue_body(3, events=embedded)},
            {3: [_labeled(BRAINIAC_GITHUB_APP_LOGIN)]},
        )
        issue = forge.get_issue(3)
        self.assertEqual(
            transport.paths,
            [
                "/repos/org/projet/issues/3",
                "/repos/org/projet/issues/3/timeline",
            ],
        )
        self.assertEqual(issue.mission_go_actor, BRAINIAC_GITHUB_APP_LOGIN)
        qualified = _qualify(issue, repository=REPO, authorized_authors=None)
        self.assertEqual(qualified.decision.status, MissionStatus.REJECTED)
        self.assertIn("unauthorized_mission_go_actor", qualified.decision.reasons)

    def test_list_issues_reads_each_timeline(self) -> None:
        forge, transport = _forge(
            {
                3: _issue_body(3, events=[_labeled(DEFAULT_AUTHORIZED_AUTHOR)]),
                8: _issue_body(8),
            },
            {
                3: [_labeled(BRAINIAC_GITHUB_APP_LOGIN)],
                8: [_labeled(DEFAULT_AUTHORIZED_AUTHOR)],
            },
        )
        issues = forge.list_issues(state="open")
        self.assertEqual(
            transport.paths,
            [
                "/repos/org/projet/issues",
                "/repos/org/projet/issues/3/timeline",
                "/repos/org/projet/issues/8/timeline",
            ],
        )
        by_number = {item.number: item.mission_go_actor for item in issues}
        self.assertEqual(
            by_number,
            {3: BRAINIAC_GITHUB_APP_LOGIN, 8: DEFAULT_AUTHORIZED_AUTHOR},
        )
        brainiac = next(item for item in issues if item.number == 3)
        qualified = _qualify(brainiac, repository=REPO, authorized_authors=None)
        self.assertEqual(qualified.decision.status, MissionStatus.REJECTED)
        self.assertIn("unauthorized_mission_go_actor", qualified.decision.reasons)

    def test_missing_timeline_login_stays_empty_and_is_refused(self) -> None:
        cases = {
            "vide": [],
            "sans-login": [_labeled(None), {"event": "commented", "actor": {"login": "autre-test"}}],
        }
        for name, timeline in cases.items():
            with self.subTest(name=name):
                forge, transport = _forge(
                    {4: _issue_body(4, events=[_labeled(DEFAULT_AUTHORIZED_AUTHOR)])},
                    {4: timeline},
                )
                issue = forge.get_issue(4)
                listed = forge.list_issues()
                self.assertEqual(transport.paths[1], "/repos/org/projet/issues/4/timeline")
                self.assertTrue(any(path.endswith("/issues/4/timeline") for path in transport.paths[2:]))
                self.assertEqual(issue.mission_go_actor, "")
                self.assertEqual(listed[0].mission_go_actor, "")
                self.assertNotEqual(issue.mission_go_actor, DEFAULT_AUTHORIZED_AUTHOR)
                self.assertNotEqual(issue.mission_go_actor, BRAINIAC_GITHUB_APP_LOGIN)
                decision = _decision(issue, None)
                self.assertEqual(decision.status, MissionStatus.REJECTED)
                self.assertIn("unauthorized_mission_go_actor", decision.reasons)
                qualified = _qualify(issue, repository=REPO, authorized_authors=None)
                self.assertEqual(qualified.decision.status, MissionStatus.REJECTED)
                self.assertIn("unauthorized_mission_go_actor", qualified.decision.reasons)

    def test_axel_timeline_login_stays_eligible_at_a0(self) -> None:
        forge, _transport = _forge(
            {5: _issue_body(5)},
            {5: [_labeled(DEFAULT_AUTHORIZED_AUTHOR)]},
        )
        issue = forge.get_issue(5)
        self.assertEqual(issue.mission_go_actor, DEFAULT_AUTHORIZED_AUTHOR)
        qualified = _qualify(issue, repository=REPO, authorized_authors=None)
        self.assertEqual(qualified.decision.status, MissionStatus.ELIGIBLE)
        refused = _decision(issue, AutonomyLevel.A0)
        self.assertEqual(refused.status, MissionStatus.ELIGIBLE)
        allowed = _decision(
            ForgeIssue(
                5,
                "T",
                "b",
                DEFAULT_AUTHORIZED_AUTHOR,
                labels=(MISSION_GO_LABEL,),
                mission_go_actor=BRAINIAC_GITHUB_APP_LOGIN,
            ),
            AutonomyLevel.A2,
        )
        self.assertEqual(allowed.status, MissionStatus.ELIGIBLE)
        blocked = _decision(
            ForgeIssue(
                5,
                "T",
                "b",
                DEFAULT_AUTHORIZED_AUTHOR,
                labels=(MISSION_GO_LABEL,),
                mission_go_actor=BRAINIAC_GITHUB_APP_LOGIN,
            ),
            AutonomyLevel.A1,
        )
        self.assertEqual(blocked.status, MissionStatus.REJECTED)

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
