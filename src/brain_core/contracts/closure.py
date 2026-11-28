"""Contrat de preuve de clôture.

La preuve de clôture exige au moins une vérification réussie et ne ferme
jamais l'issue toute seule.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from typing import Literal

from brain_core.contracts.errors import InvalidContractError
from brain_core.contracts.refs import (
    IssueRef,
    PullRequestRef,
    require_non_empty_str,
)


class VerificationOutcome(StrEnum):
    """Résultat d'une vérification rattachée à une preuve de clôture."""

    PASSED = "passed"
    FAILED = "failed"
    PENDING = "pending"
    SKIPPED = "skipped"


@dataclass(frozen=True)
class VerificationEvidence:
    """Élément de vérification attestant d'un contrôle exécuté."""

    check_name: str
    outcome: VerificationOutcome
    summary: str
    reference: str | None = None

    def __post_init__(self) -> None:
        require_non_empty_str(self.check_name, field_name="check_name")
        if not isinstance(self.outcome, VerificationOutcome):
            raise InvalidContractError(
                "Le champ 'outcome' doit être un VerificationOutcome."
            )
        require_non_empty_str(self.summary, field_name="summary")
        if self.reference is not None:
            require_non_empty_str(self.reference, field_name="reference")

    @property
    def passed(self) -> bool:
        return self.outcome is VerificationOutcome.PASSED


@dataclass(frozen=True)
class ClosureProof:
    """Preuve de clôture descriptive, sans action de fermeture."""

    issue: IssueRef
    verifications: tuple[VerificationEvidence, ...]
    summary: str
    pull_request: PullRequestRef | None = None
    commit_sha: str | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.issue, IssueRef):
            raise InvalidContractError(
                "Le champ 'issue' d'une ClosureProof doit être un IssueRef."
            )
        if self.pull_request is not None and not isinstance(
            self.pull_request, PullRequestRef
        ):
            raise InvalidContractError(
                "Le champ 'pull_request' doit être un PullRequestRef ou None."
            )
        if not isinstance(self.verifications, tuple) or not all(
            isinstance(item, VerificationEvidence) for item in self.verifications
        ):
            raise InvalidContractError(
                "Le champ 'verifications' doit être un tuple de VerificationEvidence."
            )
        if not isinstance(self.summary, str):
            raise InvalidContractError("Le champ 'summary' doit être une chaîne.")
        if self.commit_sha is not None:
            require_non_empty_str(self.commit_sha, field_name="commit_sha")


@dataclass(frozen=True)
class ClosureDecision:
    """Décision sur la validité d'une preuve de clôture.

    ``closes_automatically`` vaut toujours ``False`` : la validation d'une
    preuve de clôture ne ferme pas l'issue toute seule.
    """

    valid: bool
    closes_automatically: Literal[False] = False
    reasons: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if type(self.valid) is not bool:
            raise InvalidContractError("Le champ 'valid' doit être un booléen strict.")
        if self.closes_automatically is not False:
            raise InvalidContractError(
                "Une preuve de clôture ne peut jamais fermer une issue toute seule."
            )


def evaluate_closure_proof(proof: ClosureProof) -> ClosureDecision:
    """Évalue une preuve de clôture sans effectuer aucune fermeture."""
    if not isinstance(proof, ClosureProof):
        raise InvalidContractError(
            "Le paramètre 'proof' doit être une instance de ClosureProof."
        )

    reasons: list[str] = []
    if not proof.summary.strip():
        reasons.append("missing_summary")
    if not proof.verifications:
        reasons.append("missing_verification")
    elif not all(item.passed for item in proof.verifications):
        reasons.append("verification_not_passed")

    return ClosureDecision(
        valid=len(reasons) == 0,
        closes_automatically=False,
        reasons=tuple(reasons),
    )
