"""Contrats hors réseau décrivant la boucle de brain-core-pro."""

from brain_core.contracts.closure import (
    ClosureDecision,
    ClosureProof,
    VerificationEvidence,
    VerificationOutcome,
    evaluate_closure_proof,
)
from brain_core.contracts.errors import (
    ContractError,
    InvalidContractError,
)
from brain_core.contracts.execution import (
    ExecutionAdapter,
    ExecutionRequest,
    ExecutionResult,
    ExecutionStatus,
    NullExecutionAdapter,
)
from brain_core.contracts.gates import (
    REQUIRED_MERGE_CHECK,
    CheckResult,
    DeployGateRequest,
    GateDecision,
    MergeGateRequest,
    evaluate_deploy_gate,
    evaluate_merge_gate,
)
from brain_core.contracts.mission import (
    ACCEPTANCE_ROOT,
    DEFAULT_AUTHORIZED_AUTHOR,
    MISSION_GO_LABEL,
    OPEN_ISSUE_STATE,
    PROPOSITION_LABEL,
    STOP_LABEL,
    IssueSnapshot,
    Mission,
    MissionDecision,
    MissionStatus,
    acceptance_directory,
    evaluate_mission,
    is_stop_active,
)
from brain_core.contracts.refs import (
    IssueRef,
    PullRequestRef,
)

__all__ = [
    "ACCEPTANCE_ROOT",
    "CheckResult",
    "ClosureDecision",
    "ClosureProof",
    "ContractError",
    "DEFAULT_AUTHORIZED_AUTHOR",
    "DeployGateRequest",
    "ExecutionAdapter",
    "ExecutionRequest",
    "ExecutionResult",
    "ExecutionStatus",
    "GateDecision",
    "InvalidContractError",
    "IssueRef",
    "IssueSnapshot",
    "MISSION_GO_LABEL",
    "MergeGateRequest",
    "Mission",
    "MissionDecision",
    "MissionStatus",
    "NullExecutionAdapter",
    "OPEN_ISSUE_STATE",
    "PROPOSITION_LABEL",
    "PullRequestRef",
    "REQUIRED_MERGE_CHECK",
    "STOP_LABEL",
    "VerificationEvidence",
    "VerificationOutcome",
    "acceptance_directory",
    "evaluate_closure_proof",
    "evaluate_deploy_gate",
    "evaluate_merge_gate",
    "evaluate_mission",
    "is_stop_active",
]
