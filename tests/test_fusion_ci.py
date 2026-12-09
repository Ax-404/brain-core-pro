"""Essai de fusion automatique, forge factice, hors réseau."""

from __future__ import annotations

import ast
import json
import threading
import unittest
from datetime import datetime, timezone
from pathlib import Path

from brain_core.autonomy.fusion_policy import (
    ACTOR,
    SWITCH_ON,
    FusionConstraints,
    FusionObservations,
    FusionPolicyRequest,
)
from brain_core.fusion_ci import (
    AutoMergeDecision,
    FusionCiError,
    MergeTarget,
    attempt_ci_merge,
)


ROOT = Path(__file__).resolve().parents[1]
REPO = "depot/public"
WHEN = datetime(2026, 12, 6, 12, 0, tzinfo=timezone.utc)
HEAD = "a" * 40
OTHER = "b" * 40
HIDDEN = "valeur-qui-ne-doit-pas-sortir"


class FakeForge:
    """Note une acceptation. N'ouvre aucun appel réseau."""

    def __init__(self, head: str = HEAD) -> None:
        self.head = head
        self.notes: list[tuple[int, str]] = []
        self.fail_read = False
        self.fail_note = False

    def current_head(self, pull: int) -> str:
        del pull
        if self.fail_read:
            raise FusionCiError("illisible")
        return self.head

    def recorded(self, pull: int, sha: str) -> bool:
        return (pull, sha) in self.notes

    def note(self, pull: int, sha: str) -> None:
        if self.fail_note:
            raise FusionCiError("illisible")
        self.notes.append((pull, sha))


class FlipForge(FakeForge):
    """La seconde lecture de tête renvoie un autre sha."""

    def __init__(self) -> None:
        super().__init__(HEAD)
        self.reads = 0

    def current_head(self, pull: int) -> str:
        del pull
        self.reads += 1
        if self.reads >= 2:
            return OTHER
        return HEAD


def _observations(**overrides: object) -> FusionObservations:
    values: dict[str, object] = {
        "test_green": True,
        "secrets_green": True,
        "verification": "success",
        "posted_by_expected_app": True,
        "up_to_date": True,
        "verdict": "PRÊT",
        "head_sha": HEAD,
        "observed_sha": HEAD,
    }
    values.update(overrides)
    return FusionObservations(**values)  # type: ignore[arg-type]


def _constraints(**overrides: object) -> FusionConstraints:
    values: dict[str, object] = {
        "destructive_migration": False,
        "rollback_possible": True,
        "actor": ACTOR,
        "switch": SWITCH_ON,
        "redeployed": True,
        "status_live": True,
    }
    values.update(overrides)
    return FusionConstraints(**values)  # type: ignore[arg-type]


def _request(
    *,
    paths: tuple[str, ...] = ("src/brain_core/lecture.py",),
    observations: FusionObservations | None = None,
    constraints: FusionConstraints | None = None,
) -> FusionPolicyRequest:
    return FusionPolicyRequest(
        paths=paths,
        observations=_observations() if observations is None else observations,
        constraints=_constraints() if constraints is None else constraints,
    )


def _target(sha: str = HEAD, pull: int = 7) -> MergeTarget:
    return MergeTarget(repository=REPO, pull=pull, head_sha=sha)


def _lines(captured: unittest._AssertLogsContext) -> list[dict[str, object]]:
    found: list[dict[str, object]] = []
    for line in captured.output:
        start = line.find("{")
        if start >= 0:
            found.append(json.loads(line[start:]))
    return found


class TestAutoMerge(unittest.TestCase):
    def test_ready_notes_once_and_real_merge_stays_outside(self) -> None:
        forge = FakeForge()
        with self.assertLogs("brain_core.cycle_journal", level="INFO") as captured:
            decision = attempt_ci_merge(forge, _target(), _request(), now=WHEN)
        self.assertEqual(decision.decision, "accept")
        self.assertEqual(decision.reasons, ("ready",))
        self.assertIs(decision.merges, False)
        self.assertEqual(forge.notes, [(7, HEAD)])
        payload = _lines(captured)[0]
        self.assertEqual(payload["decision"], "accept")
        self.assertEqual(payload["reason"], "ready")
        self.assertEqual(payload["sha"], HEAD)
        self.assertNotIn("merge", payload)

    def test_each_missing_condition_refuses_without_a_note(self) -> None:
        cases = (
            (_request(paths=("docs/politique-autonomie.yml",)), "governance_touched"),
            (_request(observations=_observations(test_green=False)), "ci_red"),
            (_request(observations=_observations(secrets_green=False)), "ci_red"),
            (_request(observations=_observations(verification="")), "verification_absent"),
            (
                _request(observations=_observations(posted_by_expected_app=False)),
                "verification_absent",
            ),
            (_request(observations=_observations(up_to_date=False)), "branch_behind"),
            (
                _request(observations=_observations(head_sha=HEAD, observed_sha="b" * 40)),
                "sha_mismatch",
            ),
            (_request(observations=_observations(verdict="")), "verdict_absent"),
            (_request(constraints=_constraints(destructive_migration=True)), "destructive_migration"),
            (_request(constraints=_constraints(rollback_possible=False)), "rollback_missing"),
            (_request(constraints=_constraints(actor="Axel")), "actor_refused"),
            (_request(constraints=_constraints(redeployed=False)), "inoperative"),
            (_request(constraints=_constraints(status_live=False)), "inoperative"),
        )
        for request, reason in cases:
            with self.subTest(reason=reason):
                forge = FakeForge()
                with self.assertLogs("brain_core.cycle_journal", level="INFO") as captured:
                    decision = attempt_ci_merge(forge, _target(), request, now=WHEN)
                self.assertEqual(decision.decision, "refuse")
                self.assertIn(reason, decision.reasons)
                self.assertIs(decision.merges, False)
                self.assertEqual(forge.notes, [])
                self.assertIn(reason, captured.output[-1])
                self.assertNotIn(HIDDEN, captured.output[-1])

    def test_switch_absent_empty_or_other_is_refused_and_not_copied(self) -> None:
        cases = (
            (None, "switch_absent"),
            ("", "switch_absent"),
            ("   ", "switch_absent"),
            (HIDDEN, "switch_refused"),
        )
        for switch, reason in cases:
            with self.subTest(reason=reason):
                forge = FakeForge()
                request = _request(constraints=_constraints(switch=switch))
                with self.assertLogs("brain_core.cycle_journal", level="INFO") as captured:
                    decision = attempt_ci_merge(forge, _target(), request, now=WHEN)
                self.assertEqual(decision.decision, "refuse")
                self.assertIn(reason, decision.reasons)
                self.assertNotIn(HIDDEN, " ".join(decision.reasons))
                self.assertNotIn(HIDDEN, " ".join(captured.output))
                self.assertEqual(forge.notes, [])

    def test_unknown_condition_refuses(self) -> None:
        forge = FakeForge()
        decision = attempt_ci_merge(
            forge,
            _target(),
            _request(),
            unknown=("verification",),
            now=WHEN,
        )
        self.assertEqual(decision.reasons, ("indeterminate",))
        self.assertEqual(forge.notes, [])

    def test_changed_head_refuses(self) -> None:
        forge = FakeForge(OTHER)
        with self.assertLogs("brain_core.cycle_journal", level="INFO") as captured:
            decision = attempt_ci_merge(forge, _target(HEAD), _request(), now=WHEN)
        self.assertEqual(decision.reasons, ("head_changed",))
        self.assertEqual(forge.notes, [])
        self.assertIn("head_changed", captured.output[-1])
        self.assertNotIn(OTHER, " ".join(decision.reasons))

    def test_head_that_moves_before_the_note_is_not_accepted(self) -> None:
        forge = FlipForge()
        with self.assertLogs("brain_core.cycle_journal", level="INFO") as captured:
            decision = attempt_ci_merge(forge, _target(HEAD), _request(), now=WHEN)
        self.assertEqual(decision.decision, "refuse")
        self.assertEqual(decision.reasons, ("head_changed",))
        self.assertIs(decision.merges, False)
        self.assertEqual(forge.notes, [])
        self.assertGreaterEqual(forge.reads, 2)
        self.assertIn("head_changed", captured.output[-1])
        self.assertNotIn(OTHER, " ".join(decision.reasons))
        self.assertNotIn(OTHER, " ".join(captured.output))

    def test_crossing_attempts_note_once(self) -> None:
        forge = FakeForge()
        barrier = threading.Barrier(2)
        outcomes: list[str] = []
        guard = threading.Lock()

        def worker() -> None:
            barrier.wait()
            decision = attempt_ci_merge(forge, _target(), _request(), now=WHEN)
            with guard:
                outcomes.append(decision.decision)

        first = threading.Thread(target=worker)
        second = threading.Thread(target=worker)
        first.start()
        second.start()
        first.join()
        second.join()
        self.assertEqual(forge.notes, [(7, HEAD)])
        self.assertEqual(sorted(outcomes), ["accept", "unchanged"])
        self.assertIs(
            attempt_ci_merge(forge, _target(), _request(), now=WHEN).merges,
            False,
        )

    def test_same_head_is_noted_only_once(self) -> None:
        forge = FakeForge()
        first = attempt_ci_merge(forge, _target(), _request(), now=WHEN)
        second = attempt_ci_merge(forge, _target(), _request(), now=WHEN)
        self.assertEqual(first.decision, "accept")
        self.assertEqual(second.decision, "unchanged")
        self.assertEqual(second.reasons, ("idempotent",))
        self.assertEqual(forge.notes, [(7, HEAD)])
        self.assertIs(first.merges, False)
        self.assertIs(second.merges, False)

    def test_unreadable_head_or_note_refuses(self) -> None:
        unread = FakeForge()
        unread.fail_read = True
        refused = attempt_ci_merge(unread, _target(), _request(), now=WHEN)
        self.assertEqual(refused.reasons, ("indeterminate",))
        self.assertEqual(unread.notes, [])
        unnoted = FakeForge()
        unnoted.fail_note = True
        blocked = attempt_ci_merge(unnoted, _target(), _request(), now=WHEN)
        self.assertEqual(blocked.reasons, ("indeterminate",))
        self.assertEqual(unnoted.notes, [])

    def test_other_actor_and_bad_identity_do_not_note(self) -> None:
        forge = FakeForge()
        other = attempt_ci_merge(
            forge,
            _target(),
            _request(constraints=_constraints(actor="agent")),
            now=WHEN,
        )
        self.assertIn("actor_refused", other.reasons)
        self.assertEqual(forge.notes, [])
        broken = attempt_ci_merge(
            forge,
            MergeTarget(repository=REPO, pull=7, head_sha="pas-un-sha"),
            _request(),
            now=WHEN,
        )
        self.assertEqual(broken.reasons, ("indeterminate",))
        self.assertEqual(forge.notes, [])

    def test_real_merge_cannot_be_forced_and_github_is_not_called(self) -> None:
        with self.assertRaises(FusionCiError):
            AutoMergeDecision(decision="accept", reasons=("ready",), merges=True)  # type: ignore[arg-type]
        source = (ROOT / "src" / "brain_core" / "fusion_ci.py").read_text(encoding="utf-8")
        github = (ROOT / "src" / "brain_core" / "forge" / "github.py").read_text(encoding="utf-8")
        self.assertNotIn("urllib", source)
        self.assertNotIn("socket", source)
        self.assertNotIn("subprocess", source)
        tree = ast.parse(github)
        names = [
            node.name
            for node in ast.walk(tree)
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
        ]
        self.assertNotIn("merge", names)
        self.assertNotIn("note", names)
        policy = (ROOT / "docs" / "politique-autonomie.yml").read_text(encoding="utf-8")
        self.assertIn("merge: A2\n", policy)
        self.assertIn("auto_merge: false\n", policy)
        command = (ROOT / "src" / "brain_core" / "commande.py").read_text(encoding="utf-8")
        self.assertIn("attempt_ci_merge", command)


if __name__ == "__main__":
    unittest.main()
