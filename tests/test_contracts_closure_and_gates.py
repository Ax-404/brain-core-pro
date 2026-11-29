"""Tests unitaires hors réseau pour la preuve de clôture et les garde-fous."""

from __future__ import annotations

import unittest

from brain_core.contracts import (
    REQUIRED_MERGE_CHECK,
    CheckResult,
    ClosureDecision,
    ClosureProof,
    DeployGateRequest,
    GateDecision,
    InvalidContractError,
    IssueRef,
    MergeGateRequest,
    PullRequestRef,
    VerificationEvidence,
    VerificationOutcome,
    evaluate_closure_proof,
    evaluate_deploy_gate,
    evaluate_merge_gate,
)


REPO_EXAMPLE = "example.invalid/org/projet"


class TestClosureProof(unittest.TestCase):
    def _issue_ref(self, number: int = 12) -> IssueRef:
        return IssueRef(
            repository=REPO_EXAMPLE,
            number=number,
            url=f"https://example.invalid/org/projet/issues/{number}",
        )

    def _pr_ref(self, number: int = 12) -> PullRequestRef:
        return PullRequestRef(
            repository=REPO_EXAMPLE,
            number=number,
            url=f"https://example.invalid/org/projet/pulls/{number}",
        )

    def test_valid_proof_requires_passed_verification_and_never_auto_closes(self) -> None:
        evidence = VerificationEvidence(
            check_name=REQUIRED_MERGE_CHECK,
            outcome=VerificationOutcome.PASSED,
            summary="Suite de tests hors réseau verte.",
            reference="https://ci.example.invalid/runs/101",
        )
        proof = ClosureProof(
            issue=self._issue_ref(12),
            pull_request=self._pr_ref(12),
            verifications=(evidence,),
            summary="Contrats vérifiés localement.",
            commit_sha="0123456789abcdef0123456789abcdef01234567",
        )

        decision = evaluate_closure_proof(proof)

        self.assertTrue(decision.valid)
        self.assertFalse(decision.closes_automatically)
        self.assertEqual(decision.reasons, ())
        self.assertFalse(hasattr(proof, "close"))
        self.assertFalse(hasattr(proof, "close_issue"))
        self.assertFalse(hasattr(decision, "close"))

    def test_rejects_missing_or_non_passed_verifications_and_blank_summary(self) -> None:
        empty_proof = ClosureProof(
            issue=self._issue_ref(1),
            verifications=(),
            summary="   ",
        )
        empty_decision = evaluate_closure_proof(empty_proof)
        self.assertFalse(empty_decision.valid)
        self.assertFalse(empty_decision.closes_automatically)
        self.assertEqual(
            empty_decision.reasons,
            ("missing_summary", "missing_verification"),
        )

        for bad_outcome in (
            VerificationOutcome.FAILED,
            VerificationOutcome.PENDING,
            VerificationOutcome.SKIPPED,
        ):
            with self.subTest(outcome=bad_outcome):
                proof = ClosureProof(
                    issue=self._issue_ref(2),
                    verifications=(
                        VerificationEvidence(
                            check_name=REQUIRED_MERGE_CHECK,
                            outcome=VerificationOutcome.PASSED,
                            summary="Premier contrôle vert.",
                        ),
                        VerificationEvidence(
                            check_name="scan-secrets",
                            outcome=bad_outcome,
                            summary="Second contrôle non réussi.",
                        ),
                    ),
                    summary="Vérification incomplète.",
                )
                decision = evaluate_closure_proof(proof)
                self.assertFalse(decision.valid)
                self.assertFalse(decision.closes_automatically)
                self.assertEqual(decision.reasons, ("verification_not_passed",))

    def test_closure_decision_forbids_auto_close_flag(self) -> None:
        with self.assertRaises(InvalidContractError):
            ClosureDecision(valid=True, closes_automatically=True)  # type: ignore[arg-type]

    def test_closure_proof_enforces_issue_and_pr_type_separation(self) -> None:
        with self.assertRaises(InvalidContractError):
            ClosureProof(
                issue=self._pr_ref(3),  # type: ignore[arg-type]
                verifications=(),
                summary="Type invalide.",
            )
        with self.assertRaises(InvalidContractError):
            ClosureProof(
                issue=self._issue_ref(3),
                pull_request=self._issue_ref(3),  # type: ignore[arg-type]
                verifications=(),
                summary="Type invalide.",
            )


class TestMergeGate(unittest.TestCase):
    def _pr_ref(self, number: int = 5) -> PullRequestRef:
        return PullRequestRef(
            repository=REPO_EXAMPLE,
            number=number,
            url=f"https://example.invalid/org/projet/pulls/{number}",
        )

    def test_refuses_by_default_and_uses_brain_pro_ci_verification(self) -> None:
        self.assertEqual(REQUIRED_MERGE_CHECK, "brain-pro-ci/verification")
        decision = evaluate_merge_gate(MergeGateRequest(pull_request=self._pr_ref()))

        self.assertFalse(decision.allowed)
        self.assertEqual(
            decision.reasons,
            ("required_check_missing", "owner_approval_missing"),
        )

    def test_requires_both_required_check_and_caller_owner_approval(self) -> None:
        passed_check = CheckResult(name="brain-pro-ci/verification", passed=True)

        without_owner = evaluate_merge_gate(
            MergeGateRequest(
                pull_request=self._pr_ref(),
                checks=(passed_check,),
                owner_approved=False,
            )
        )
        self.assertFalse(without_owner.allowed)
        self.assertEqual(without_owner.reasons, ("owner_approval_missing",))

        without_check = evaluate_merge_gate(
            MergeGateRequest(
                pull_request=self._pr_ref(),
                checks=(CheckResult(name="autre-controle", passed=True),),
                owner_approved=True,
            )
        )
        self.assertFalse(without_check.allowed)
        self.assertEqual(without_check.reasons, ("required_check_missing",))

        failed_check = evaluate_merge_gate(
            MergeGateRequest(
                pull_request=self._pr_ref(),
                checks=(CheckResult(name="brain-pro-ci/verification", passed=False),),
                owner_approved=True,
            )
        )
        self.assertFalse(failed_check.allowed)
        self.assertEqual(failed_check.reasons, ("required_check_not_passed",))

        duplicate_mixed = evaluate_merge_gate(
            MergeGateRequest(
                pull_request=self._pr_ref(),
                checks=(
                    CheckResult(name="brain-pro-ci/verification", passed=True),
                    CheckResult(name="brain-pro-ci/verification", passed=False),
                ),
                owner_approved=True,
            )
        )
        self.assertFalse(duplicate_mixed.allowed)
        self.assertEqual(duplicate_mixed.reasons, ("required_check_not_passed",))

        allowed = evaluate_merge_gate(
            MergeGateRequest(
                pull_request=self._pr_ref(),
                checks=(passed_check,),
                owner_approved=True,
            )
        )
        self.assertTrue(allowed.allowed)
        self.assertEqual(allowed.reasons, ())

    def test_stop_active_blocks_merge_even_when_approved_and_green(self) -> None:
        decision = evaluate_merge_gate(
            MergeGateRequest(
                pull_request=self._pr_ref(),
                checks=(CheckResult(name="brain-pro-ci/verification", passed=True),),
                owner_approved=True,
                stop_active=True,
            )
        )
        self.assertFalse(decision.allowed)
        self.assertEqual(decision.reasons, ("stop_active",))

    def test_owner_approval_must_be_strict_boolean_and_pr_must_be_pr_ref(self) -> None:
        for invalid_bool in (1, 0, "true", None):
            with self.subTest(owner_approved=invalid_bool):
                with self.assertRaises(InvalidContractError):
                    MergeGateRequest(
                        pull_request=self._pr_ref(),
                        owner_approved=invalid_bool,  # type: ignore[arg-type]
                    )

        with self.assertRaises(InvalidContractError):
            MergeGateRequest(
                pull_request=IssueRef(repository=REPO_EXAMPLE, number=5),  # type: ignore[arg-type]
            )


class TestDeployGate(unittest.TestCase):
    def test_refuses_by_default_and_when_only_one_condition_holds(self) -> None:
        default_decision = evaluate_deploy_gate(DeployGateRequest())
        self.assertFalse(default_decision.allowed)
        self.assertEqual(
            default_decision.reasons,
            ("staging_not_validated", "owner_explicit_yes_missing"),
        )

        only_staging = evaluate_deploy_gate(
            DeployGateRequest(staging_validated=True, owner_explicit_yes=False)
        )
        self.assertFalse(only_staging.allowed)
        self.assertEqual(only_staging.reasons, ("owner_explicit_yes_missing",))

        only_yes = evaluate_deploy_gate(
            DeployGateRequest(staging_validated=False, owner_explicit_yes=True)
        )
        self.assertFalse(only_yes.allowed)
        self.assertEqual(only_yes.reasons, ("staging_not_validated",))

    def test_allows_only_when_both_staging_and_explicit_yes_are_true(self) -> None:
        request = DeployGateRequest(
            staging_validated=True,
            owner_explicit_yes=True,
            release_ref="v0.1.0-exemple",
        )
        decision = evaluate_deploy_gate(request)
        self.assertTrue(decision.allowed)
        self.assertEqual(decision.reasons, ())
        self.assertFalse(hasattr(request, "deploy"))
        self.assertFalse(hasattr(decision, "deploy"))

    def test_stop_active_and_non_bools_are_rejected(self) -> None:
        stopped = evaluate_deploy_gate(
            DeployGateRequest(
                staging_validated=True,
                owner_explicit_yes=True,
                stop_active=True,
            )
        )
        self.assertFalse(stopped.allowed)
        self.assertEqual(stopped.reasons, ("stop_active",))

        for bad_value in ("oui", 1, None):
            with self.subTest(bad_value=bad_value):
                with self.assertRaises(InvalidContractError):
                    DeployGateRequest(
                        staging_validated=bad_value,  # type: ignore[arg-type]
                        owner_explicit_yes=True,
                    )
                with self.assertRaises(InvalidContractError):
                    DeployGateRequest(
                        staging_validated=True,
                        owner_explicit_yes=bad_value,  # type: ignore[arg-type]
                    )

    def test_gate_decision_default_is_deny(self) -> None:
        self.assertFalse(GateDecision().allowed)
        with self.assertRaises(InvalidContractError):
            GateDecision(allowed=True, reasons=("incoherent",))


if __name__ == "__main__":
    unittest.main()
