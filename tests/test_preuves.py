"""Lecture des preuves et commentaire après correctif, hors réseau."""

from __future__ import annotations

import ast
import unittest
from pathlib import Path

from brain_core.autonomy import AutonomyLevel, Interrupteur, parse_policy
from brain_core.contracts import VerificationOutcome
from brain_core.forge.github import GitHubForge, TransportRequest
from brain_core.preuves import MARKER, prepare_fix_comment


ROOT = Path(__file__).resolve().parents[1]
SHA = "0123456789abcdef0123456789abcdef01234567"
TOKEN = "jeton-factice-preuves"  # nosec B105 # valeur factice
POLICY_PATH = ROOT / "docs" / "politique-autonomie.yml"


def _checks() -> dict[str, object]:
    return {
        "check_runs": [
            {
                "id": 4,
                "name": "brain-pro-ci/verification",
                "status": "completed",
                "conclusion": "success",
                "html_url": "https://example.invalid/controle",
            }
        ]
    }


def _reviews() -> list[dict[str, object]]:
    return [
        {
            "id": 8,
            "state": "APPROVED",
            "body": "vu https://example.invalid/revue",
            "user": {"login": "Ax-404"},
        }
    ]


def _forge(
    recorded: list[TransportRequest],
    *,
    comments: list[dict[str, object]] | None = None,
    checks: object | None = None,
    reviews: object | None = None,
) -> GitHubForge:
    def transport(request: TransportRequest) -> object:
        recorded.append(request)
        if request.method == "GET" and request.path.endswith("/check-runs"):
            return _checks() if checks is None else checks
        if request.method == "GET" and request.path.endswith("/reviews"):
            return _reviews() if reviews is None else reviews
        if request.method == "GET" and request.path.endswith("/comments"):
            return [] if comments is None else comments
        if request.method == "POST" and request.path.endswith("/comments"):
            body = ""
            if request.json_body is not None:
                body = str(request.json_body.get("body") or "")
            return {"id": 3, "body": body, "user": {"login": "Ax-404"}}
        raise AssertionError(f"Requête inattendue : {request.method} {request.path}")

    return GitHubForge(
        owner="example.invalid",
        repo="projet",
        transport=transport,
        token=TOKEN,
    )


class TestProofReading(unittest.TestCase):
    def test_a0_calculates_and_does_not_comment(self) -> None:
        recorded: list[TransportRequest] = []
        policy = parse_policy(POLICY_PATH.read_text(encoding="utf-8"))
        self.assertIs(policy.level_for("approve"), AutonomyLevel.A0)
        decision = prepare_fix_comment(
            _forge(recorded),
            pull_number=7,
            commit_sha=SHA,
            issue_number=7,
            policy=policy,
        )
        self.assertTrue(decision.readable)
        self.assertTrue(decision.calculated)
        self.assertFalse(decision.commented)
        self.assertEqual(decision.verifications[0].check_name, "brain-pro-ci/verification")
        self.assertIs(decision.verifications[0].outcome, VerificationOutcome.PASSED)
        self.assertEqual(decision.verifications[0].reference, "controle-4")
        self.assertNotIn("https", decision.verifications[0].summary)
        self.assertEqual(decision.reviews[0].reference, "revue-8")
        self.assertEqual(decision.reviews[0].kind, "revue")
        self.assertNotIn("https", decision.reviews[0].summary)
        self.assertIsNotNone(decision.closure)
        assert decision.closure is not None  # nosec B101 # assertion de test
        self.assertTrue(decision.closure.valid)
        self.assertFalse(decision.closure.closes_automatically)
        self.assertIn(MARKER, decision.body)
        self.assertNotIn("https", decision.body)
        self.assertNotIn(TOKEN, decision.body)
        self.assertNotIn("example.invalid", decision.body)
        self.assertEqual([request.method for request in recorded], ["GET", "GET", "GET"])
        self.assertTrue(recorded[0].path.endswith("/check-runs"))
        self.assertTrue(recorded[1].path.endswith("/reviews"))
        self.assertTrue(recorded[2].path.endswith("/comments"))

    def test_a2_posts_one_marked_comment_and_a_second_call_does_not(self) -> None:
        recorded: list[TransportRequest] = []
        text = POLICY_PATH.read_text(encoding="utf-8").replace("approve: A0", "approve: A2", 1)
        policy = parse_policy(text)
        self.assertIs(policy.level_for("merge"), AutonomyLevel.A2)
        decision = prepare_fix_comment(
            _forge(recorded),
            pull_number=7,
            commit_sha=SHA,
            issue_number=7,
            policy=policy,
        )
        posts = [request for request in recorded if request.method == "POST"]
        self.assertTrue(decision.commented)
        self.assertEqual(len(posts), 1)
        self.assertTrue(posts[0].path.endswith("/comments"))
        self.assertEqual(set((posts[0].json_body or {}).keys()), {"body"})
        body = str((posts[0].json_body or {})["body"])
        self.assertIn(MARKER, body)
        self.assertNotIn("https", body)
        self.assertNotIn(TOKEN, body)
        self.assertNotIn("example.invalid", body)
        self.assertFalse(decision.closure.closes_automatically)  # type: ignore[union-attr]

        again_recorded: list[TransportRequest] = []
        again = prepare_fix_comment(
            _forge(again_recorded, comments=[{"id": 3, "body": body}]),
            pull_number=7,
            commit_sha=SHA,
            issue_number=7,
            policy=policy,
        )
        self.assertTrue(again.calculated)
        self.assertFalse(again.commented)
        self.assertEqual([request.method for request in again_recorded], ["GET", "GET", "GET"])

    def test_engaged_circuit_or_unreadable_input_does_not_write(self) -> None:
        recorded: list[TransportRequest] = []
        text = POLICY_PATH.read_text(encoding="utf-8").replace("approve: A0", "approve: A2", 1)
        held = prepare_fix_comment(
            _forge(recorded),
            pull_number=7,
            commit_sha=SHA,
            issue_number=7,
            policy=parse_policy(text),
            interrupteur=Interrupteur(engaged=True, reference="interrupteur-1"),
        )
        self.assertTrue(held.calculated)
        self.assertFalse(held.commented)
        self.assertNotIn("POST", [request.method for request in recorded])

        silent_calls: list[TransportRequest] = []
        broken = prepare_fix_comment(
            _forge(silent_calls, checks={"status": 500, "body": "illisible"}),
            pull_number=7,
            commit_sha=SHA,
            issue_number=7,
            policy=parse_policy(text),
        )
        self.assertFalse(broken.readable)
        self.assertFalse(broken.calculated)
        self.assertFalse(broken.commented)
        self.assertNotIn("POST", [request.method for request in silent_calls])

        unread_policy: list[TransportRequest] = []
        refused = prepare_fix_comment(
            _forge(unread_policy),
            pull_number=7,
            commit_sha=SHA,
            issue_number=7,
            policy="approve: A3\n",
        )
        self.assertFalse(refused.commented)
        self.assertEqual(unread_policy, [])

        unread_circuit: list[TransportRequest] = []
        blocked = prepare_fix_comment(
            _forge(unread_circuit),
            pull_number=7,
            commit_sha=SHA,
            issue_number=7,
            policy=parse_policy(text),
            interrupteur="illisible",  # type: ignore[arg-type]
        )
        self.assertFalse(blocked.readable)
        self.assertFalse(blocked.commented)
        self.assertEqual(unread_circuit, [])

    def test_sources_do_not_import_a_private_client_or_the_harness(self) -> None:
        path = ROOT / "src" / "brain_core" / "preuves.py"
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
        self.assertNotIn("webhook", content.lower())
        self.assertNotIn("http.server", content)
        policy = POLICY_PATH.read_text(encoding="utf-8")
        for line in (
            "issue: A0",
            "code: A1",
            "approve: A0",
            "merge: A2",
            "deploy: A0",
            "policy_change: A0",
            "scope_change: A0",
            "mission_launch: A0",
        ):
            self.assertIn(line, policy)


if __name__ == "__main__":
    unittest.main()
