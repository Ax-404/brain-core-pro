"""Interface d'adaptateur d'exécution et implémentation nulle.

Aucun nom de machine, aucun hôte, aucun chemin privé, aucun compte et aucun
secret n'apparaît dans ce contrat.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from typing import Protocol, runtime_checkable

from brain_core.contracts.closure import VerificationEvidence
from brain_core.contracts.errors import InvalidContractError
from brain_core.contracts.mission import Mission
from brain_core.contracts.refs import (
    IssueRef,
    PullRequestRef,
    require_non_empty_str,
    require_strict_bool,
)


class ExecutionStatus(StrEnum):
    """État retourné par un adaptateur d'exécution."""

    NOOP = "noop"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    SKIPPED = "skipped"


@dataclass(frozen=True)
class ExecutionRequest:
    """Demande d'exécution d'une mission validée sur une branche dédiée."""

    mission: Mission
    branch: str
    base_branch: str
    reference_url: str | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.mission, Mission):
            raise InvalidContractError(
                "Le champ 'mission' doit être une instance de Mission."
            )
        require_non_empty_str(self.branch, field_name="branch")
        require_non_empty_str(self.base_branch, field_name="base_branch")
        if self.branch.strip() == self.base_branch.strip():
            raise InvalidContractError(
                "La branche d'exécution doit être distincte de la branche de base."
            )
        if self.reference_url is not None:
            require_non_empty_str(self.reference_url, field_name="reference_url")


@dataclass(frozen=True)
class ExecutionResult:
    """Résultat produit par un adaptateur d'exécution."""

    issue: IssueRef
    status: ExecutionStatus
    executed: bool
    summary: str
    pull_request: PullRequestRef | None = None
    verifications: tuple[VerificationEvidence, ...] = ()
    runtime_id: str | None = None
    in_progress: bool = False

    def __post_init__(self) -> None:
        if not isinstance(self.issue, IssueRef):
            raise InvalidContractError(
                "Le champ 'issue' doit être un IssueRef."
            )
        if not isinstance(self.status, ExecutionStatus):
            raise InvalidContractError(
                "Le champ 'status' doit être un ExecutionStatus."
            )
        require_strict_bool(self.executed, field_name="executed")
        require_non_empty_str(self.summary, field_name="summary")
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
        if type(self.in_progress) is not bool:
            raise InvalidContractError("Le champ 'in_progress' doit être un booléen strict.")
        if self.runtime_id is not None:
            require_non_empty_str(self.runtime_id, field_name="runtime_id")
        if self.in_progress and self.runtime_id is None:
            raise InvalidContractError("Une tâche en cours porte son identifiant.")


@runtime_checkable
class ExecutionAdapter(Protocol):
    """Port d'exécution d'une mission."""

    @property
    def name(self) -> str:
        """Identifiant public et neutre de l'adaptateur."""
        ...

    def execute(self, request: ExecutionRequest) -> ExecutionResult:
        """Exécute la demande et retourne un résultat structuré."""
        ...


class NullExecutionAdapter:
    """Implémentation nulle sans effet de bord ni appel réseau."""

    @property
    def name(self) -> str:
        return "null"

    def execute(self, request: ExecutionRequest) -> ExecutionResult:
        if not isinstance(request, ExecutionRequest):
            raise InvalidContractError(
                "Le paramètre 'request' doit être une instance de ExecutionRequest."
            )
        return ExecutionResult(
            issue=request.mission.issue,
            status=ExecutionStatus.NOOP,
            executed=False,
            summary="Adaptateur d'exécution nul : aucune exécution effectuée.",
            pull_request=None,
            verifications=(),
        )
