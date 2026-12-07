"""Tests unitaires hors réseau pour l'interface d'exécution et l'adaptateur nul."""

from __future__ import annotations

import unittest

import brain_core
from brain_core import contracts
from brain_core.contracts import (
    DEFAULT_AUTHORIZED_AUTHOR,
    MISSION_GO_LABEL,
    REQUIRED_MERGE_CHECK,
    ClosureProof,
    ExecutionAdapter,
    ExecutionRequest,
    ExecutionResult,
    ExecutionStatus,
    InvalidContractError,
    IssueRef,
    IssueSnapshot,
    NullExecutionAdapter,
    PullRequestRef,
    VerificationEvidence,
    VerificationOutcome,
    evaluate_closure_proof,
    evaluate_mission,
)


REPO_EXAMPLE = "example.invalid/org/projet"


class _StubExecutionAdapter:
    """Adaptateur factice en mémoire vérifiant la conformité au protocole."""

    @property
    def name(self) -> str:
        return "stub-hors-reseau"

    def execute(self, request: ExecutionRequest) -> ExecutionResult:
        return ExecutionResult(
            issue=request.mission.issue,
            status=ExecutionStatus.SUCCEEDED,
            executed=True,
            summary="Exécution simulée hors réseau.",
            pull_request=PullRequestRef(
                repository=request.mission.issue.repository,
                number=99,
                url="https://example.invalid/org/projet/pulls/99",
            ),
            verifications=(
                VerificationEvidence(
                    check_name=REQUIRED_MERGE_CHECK,
                    outcome=VerificationOutcome.PASSED,
                    summary="Vérification simulée verte.",
                    reference="https://ci.example.invalid/runs/99",
                ),
            ),
        )


class TestExecutionAdapter(unittest.TestCase):
    def _build_request(
        self,
        *,
        branch: str = "reprise/exemple",
        base_branch: str = "main",
    ) -> ExecutionRequest:
        decision = evaluate_mission(
            IssueSnapshot(
                ref=IssueRef(
                    repository=REPO_EXAMPLE,
                    number=7,
                    url="https://example.invalid/org/projet/issues/7",
                ),
                title="Exemple de mission",
                body="Travail sur example.invalid.",
                author=DEFAULT_AUTHORIZED_AUTHOR,
                labels=(MISSION_GO_LABEL,),
            )
        )
        assert decision.mission is not None  # nosec B101 # assertion de test
        return ExecutionRequest(
            mission=decision.mission,
            branch=branch,
            base_branch=base_branch,
            reference_url="https://example.invalid/org/projet/issues/7",
        )

    def test_null_adapter_implements_protocol_and_performs_noop(self) -> None:
        adapter = NullExecutionAdapter()
        self.assertIsInstance(adapter, ExecutionAdapter)
        self.assertEqual(adapter.name, "null")

        request = self._build_request()
        result = adapter.execute(request)

        self.assertEqual(result.issue, request.mission.issue)
        self.assertEqual(result.status, ExecutionStatus.NOOP)
        self.assertFalse(result.executed)
        self.assertIsNone(result.pull_request)
        self.assertEqual(result.verifications, ())

        proof_decision = evaluate_closure_proof(
            ClosureProof(
                issue=result.issue,
                pull_request=result.pull_request,
                verifications=result.verifications,
                summary=result.summary,
            )
        )
        self.assertFalse(proof_decision.valid)
        self.assertFalse(proof_decision.closes_automatically)

    def test_execution_request_forbids_working_directly_on_base_branch(self) -> None:
        with self.assertRaises(InvalidContractError):
            self._build_request(branch="main", base_branch="main")
        with self.assertRaises(InvalidContractError):
            self._build_request(branch="   ", base_branch="main")

    def test_custom_in_memory_adapter_composes_with_closure_proof(self) -> None:
        adapter = _StubExecutionAdapter()
        self.assertIsInstance(adapter, ExecutionAdapter)

        result = adapter.execute(self._build_request())
        self.assertEqual(result.status, ExecutionStatus.SUCCEEDED)
        self.assertTrue(result.executed)
        self.assertIsNotNone(result.pull_request)
        assert result.pull_request is not None  # nosec B101 # assertion de test
        self.assertNotEqual(result.issue.number, result.pull_request.number)

        closure_decision = evaluate_closure_proof(
            ClosureProof(
                issue=result.issue,
                pull_request=result.pull_request,
                verifications=result.verifications,
                summary=result.summary,
            )
        )
        self.assertTrue(closure_decision.valid)
        self.assertFalse(closure_decision.closes_automatically)

    def test_public_exports_include_contracts_and_keep_forge_intact(self) -> None:
        self.assertIn("contracts", brain_core.__all__)
        self.assertIn("forge", brain_core.__all__)
        for symbol in contracts.__all__:
            self.assertTrue(hasattr(contracts, symbol), msg=f"Symbole manquant: {symbol}")


if __name__ == "__main__":
    unittest.main()
