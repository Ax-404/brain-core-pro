"""Tests unitaires hors réseau pour les références et le contrat de mission."""

from __future__ import annotations

import re
import unittest
from pathlib import Path

from brain_core.contracts import (
    DEFAULT_AUTHORIZED_AUTHOR,
    MISSION_GO_LABEL,
    PROPOSITION_LABEL,
    STOP_LABEL,
    InvalidContractError,
    IssueRef,
    IssueSnapshot,
    MissionStatus,
    PullRequestRef,
    evaluate_mission,
    is_stop_active,
)


REPO_EXAMPLE = "example.invalid/org/projet"
CONTRACTS_DIR = (
    Path(__file__).resolve().parent.parent / "src" / "brain_core" / "contracts"
)


class TestNeutralRefs(unittest.TestCase):
    def test_issue_and_pull_request_numbers_are_independent(self) -> None:
        issue = IssueRef(
            repository=REPO_EXAMPLE,
            number=42,
            url="https://example.invalid/org/projet/issues/42",
        )
        pull_request = PullRequestRef(
            repository=REPO_EXAMPLE,
            number=42,
            url="https://example.invalid/org/projet/pulls/42",
        )

        self.assertEqual(issue.kind, "issue")
        self.assertEqual(pull_request.kind, "pull_request")
        self.assertNotEqual(issue, pull_request)
        self.assertEqual(len({issue, pull_request}), 2)

    def test_refs_reject_invalid_values(self) -> None:
        for invalid_number in (0, -1, True, False, "42"):
            with self.subTest(number=invalid_number):
                with self.assertRaises(InvalidContractError):
                    IssueRef(repository=REPO_EXAMPLE, number=invalid_number)  # type: ignore[arg-type]
                with self.assertRaises(InvalidContractError):
                    PullRequestRef(repository=REPO_EXAMPLE, number=invalid_number)  # type: ignore[arg-type]

        with self.assertRaises(InvalidContractError):
            IssueRef(repository="   ", number=1)
        with self.assertRaises(InvalidContractError):
            PullRequestRef(repository=REPO_EXAMPLE, number=1, url="  ")

    def test_issue_snapshot_rejects_pull_request_ref(self) -> None:
        pr_ref = PullRequestRef(repository=REPO_EXAMPLE, number=7)
        with self.assertRaises(InvalidContractError):
            IssueSnapshot(
                ref=pr_ref,  # type: ignore[arg-type]
                title="Ne doit pas passer",
                body="Une PR n'est pas une issue.",
                author=DEFAULT_AUTHORIZED_AUTHOR,
            )


class TestMissionContract(unittest.TestCase):
    def _make_issue(
        self,
        *,
        number: int = 10,
        author: str = DEFAULT_AUTHORIZED_AUTHOR,
        state: str = "open",
        labels: tuple[str, ...] = (MISSION_GO_LABEL,),
    ) -> IssueSnapshot:
        return IssueSnapshot(
            ref=IssueRef(
                repository=REPO_EXAMPLE,
                number=number,
                url=f"https://example.invalid/org/projet/issues/{number}",
            ),
            title="Mission exemple",
            body="Description publique sur example.invalid.",
            author=author,
            state=state,
            labels=labels,
        )

    def test_open_issue_with_mission_go_and_ax_404_is_eligible(self) -> None:
        self.assertEqual(DEFAULT_AUTHORIZED_AUTHOR, "Ax-404")
        decision = evaluate_mission(self._make_issue())

        self.assertEqual(decision.status, MissionStatus.ELIGIBLE)
        self.assertTrue(decision.eligible)
        self.assertFalse(decision.halted)
        self.assertEqual(decision.reasons, ())
        self.assertIsNotNone(decision.mission)
        assert decision.mission is not None  # nosec B101 # assertion de test
        self.assertEqual(decision.mission.issue.number, 10)
        self.assertEqual(decision.mission.author, "Ax-404")

    def test_proposition_waits_and_is_not_a_mission(self) -> None:
        decision = evaluate_mission(self._make_issue(labels=(PROPOSITION_LABEL,)))

        self.assertEqual(decision.status, MissionStatus.WAITING_PROPOSITION)
        self.assertFalse(decision.eligible)
        self.assertFalse(decision.halted)
        self.assertIsNone(decision.mission)
        self.assertIn("proposition_waiting", decision.reasons)

    def test_proposition_blocks_even_if_mission_go_is_also_present(self) -> None:
        decision = evaluate_mission(
            self._make_issue(labels=(PROPOSITION_LABEL, MISSION_GO_LABEL))
        )

        self.assertEqual(decision.status, MissionStatus.WAITING_PROPOSITION)
        self.assertFalse(decision.eligible)
        self.assertIsNone(decision.mission)
        self.assertIn("conflicting_proposition_and_mission_go", decision.reasons)

    def test_stop_label_is_a_kill_switch_with_highest_priority(self) -> None:
        for labels in (
            (STOP_LABEL,),
            (STOP_LABEL, MISSION_GO_LABEL),
            (STOP_LABEL, PROPOSITION_LABEL),
        ):
            with self.subTest(labels=labels):
                decision = evaluate_mission(self._make_issue(labels=labels))
                self.assertEqual(decision.status, MissionStatus.STOPPED)
                self.assertFalse(decision.eligible)
                self.assertTrue(decision.halted)
                self.assertIsNone(decision.mission)
                self.assertIn("stop_label_present", decision.reasons)

        self.assertTrue(is_stop_active((STOP_LABEL,)))
        self.assertFalse(is_stop_active((MISSION_GO_LABEL,)))

    def test_global_stop_halts_even_without_stop_label(self) -> None:
        decision = evaluate_mission(self._make_issue(), global_stop=True)

        self.assertEqual(decision.status, MissionStatus.STOPPED)
        self.assertFalse(decision.eligible)
        self.assertTrue(decision.halted)
        self.assertIsNone(decision.mission)
        self.assertEqual(decision.reasons, ("global_stop_active",))
        self.assertTrue(is_stop_active((), global_stop=True))

    def test_rejects_closed_issue_or_unauthorized_author_or_missing_label(self) -> None:
        closed_decision = evaluate_mission(self._make_issue(state="closed"))
        self.assertEqual(closed_decision.status, MissionStatus.REJECTED)
        self.assertFalse(closed_decision.eligible)
        self.assertIn("issue_not_open", closed_decision.reasons)

        unauthorized_decision = evaluate_mission(self._make_issue(author="alice-test"))
        self.assertEqual(unauthorized_decision.status, MissionStatus.REJECTED)
        self.assertFalse(unauthorized_decision.eligible)
        self.assertIn("unauthorized_author", unauthorized_decision.reasons)

        blank_author_decision = evaluate_mission(
            self._make_issue(author=""),
            authorized_authors=("", "   "),
        )
        self.assertEqual(blank_author_decision.status, MissionStatus.REJECTED)
        self.assertIn("unauthorized_author", blank_author_decision.reasons)

        no_label_decision = evaluate_mission(self._make_issue(labels=()))
        self.assertEqual(no_label_decision.status, MissionStatus.REJECTED)
        self.assertIn("missing_mission_go_label", no_label_decision.reasons)

    def test_contracts_package_contains_no_hardcoded_forge_name(self) -> None:
        forbidden = re.compile(r"\b(github|gitea|gitlab|bitbucket)\b", re.IGNORECASE)
        for source_file in sorted(CONTRACTS_DIR.glob("*.py")):
            content = source_file.read_text(encoding="utf-8")
            match = forbidden.search(content)
            self.assertIsNone(
                match,
                msg=f"Nom de forge en dur détecté dans {source_file.name}: {match}",
            )


if __name__ == "__main__":
    unittest.main()
