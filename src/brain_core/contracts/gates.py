"""Garde-fous de fusion et de déploiement, refus par défaut.

Ces garde-fous sont purement déclaratifs : ils retournent une décision et ne
fusionnent ni ne déploient rien.
"""

from __future__ import annotations

from dataclasses import dataclass

from brain_core.contracts.errors import InvalidContractError
from brain_core.contracts.refs import (
    PullRequestRef,
    require_non_empty_str,
    require_strict_bool,
)


REQUIRED_MERGE_CHECK = "brain-pro-ci/verification"


@dataclass(frozen=True)
class CheckResult:
    """Résultat d'un contrôle automatisé sur une pull request."""

    name: str
    passed: bool

    def __post_init__(self) -> None:
        require_non_empty_str(self.name, field_name="name")
        require_strict_bool(self.passed, field_name="passed")


@dataclass(frozen=True)
class GateDecision:
    """Décision d'un garde-fou (refus par défaut)."""

    allowed: bool = False
    reasons: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        require_strict_bool(self.allowed, field_name="allowed")
        if self.allowed and self.reasons:
            raise InvalidContractError(
                "Une décision autorisée ne peut pas porter de motifs de refus."
            )


@dataclass(frozen=True)
class MergeGateRequest:
    """Demande d'évaluation du garde-fou de fusion.

    ``owner_approved`` est un booléen fourni explicitement par l'appelant
    (``False`` par défaut) et n'est jamais déduit ni inventé.
    """

    pull_request: PullRequestRef
    checks: tuple[CheckResult, ...] = ()
    owner_approved: bool = False
    stop_active: bool = False
    required_check: str = REQUIRED_MERGE_CHECK

    def __post_init__(self) -> None:
        if not isinstance(self.pull_request, PullRequestRef):
            raise InvalidContractError(
                "Le champ 'pull_request' doit être un PullRequestRef."
            )
        if not isinstance(self.checks, tuple) or not all(
            isinstance(check, CheckResult) for check in self.checks
        ):
            raise InvalidContractError(
                "Le champ 'checks' doit être un tuple de CheckResult."
            )
        require_strict_bool(self.owner_approved, field_name="owner_approved")
        require_strict_bool(self.stop_active, field_name="stop_active")
        require_non_empty_str(self.required_check, field_name="required_check")


def evaluate_merge_gate(request: MergeGateRequest) -> GateDecision:
    """Évalue le garde-fou de fusion (refus par défaut).

    Autorise uniquement si :
    - aucun coupe-circuit ``stop_active`` n'est enclenché ;
    - le contrôle exigé (``brain-pro-ci/verification`` par défaut) est présent
      et réussi ;
    - ``owner_approved`` vaut explicitement ``True``.
    """
    if not isinstance(request, MergeGateRequest):
        raise InvalidContractError(
            "Le paramètre 'request' doit être une instance de MergeGateRequest."
        )

    reasons: list[str] = []
    if request.stop_active:
        reasons.append("stop_active")

    matching_checks = [
        check for check in request.checks if check.name == request.required_check
    ]
    if not matching_checks:
        reasons.append("required_check_missing")
    elif not all(check.passed for check in matching_checks):
        reasons.append("required_check_not_passed")

    if not request.owner_approved:
        reasons.append("owner_approval_missing")

    return GateDecision(allowed=len(reasons) == 0, reasons=tuple(reasons))


@dataclass(frozen=True)
class DeployGateRequest:
    """Demande d'évaluation du garde-fou de déploiement.

    Refus par défaut : exige à la fois ``staging_validated=True`` et
    ``owner_explicit_yes=True``. Ce garde-fou ne déploie rien.
    """

    staging_validated: bool = False
    owner_explicit_yes: bool = False
    stop_active: bool = False
    release_ref: str | None = None

    def __post_init__(self) -> None:
        require_strict_bool(self.staging_validated, field_name="staging_validated")
        require_strict_bool(self.owner_explicit_yes, field_name="owner_explicit_yes")
        require_strict_bool(self.stop_active, field_name="stop_active")
        if self.release_ref is not None:
            require_non_empty_str(self.release_ref, field_name="release_ref")


def evaluate_deploy_gate(request: DeployGateRequest) -> GateDecision:
    """Évalue le garde-fou de déploiement sans rien déployer."""
    if not isinstance(request, DeployGateRequest):
        raise InvalidContractError(
            "Le paramètre 'request' doit être une instance de DeployGateRequest."
        )

    reasons: list[str] = []
    if request.stop_active:
        reasons.append("stop_active")
    if not request.staging_validated:
        reasons.append("staging_not_validated")
    if not request.owner_explicit_yes:
        reasons.append("owner_explicit_yes_missing")

    return GateDecision(allowed=len(reasons) == 0, reasons=tuple(reasons))
