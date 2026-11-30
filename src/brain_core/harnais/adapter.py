"""Adaptateur d'exécution branché sur le port de harnais.

``execute`` démarre puis interroge une fois. Le résultat rendu ne contient
pas le modèle demandé au transport.
"""

from __future__ import annotations

from brain_core.contracts import (
    ExecutionRequest,
    ExecutionResult,
    ExecutionStatus,
    InvalidContractError,
)
from brain_core.harnais.errors import HarnessRefusedError
from brain_core.harnais.port import (
    Authorization,
    AuthorAssignment,
    HarnessPort,
    ReviewerAssignment,
    RuntimeStatus,
    Task,
)
from brain_core.harnais.routing import (
    DEFAULT_HARNESS_ID,
    author_route,
    known_harness_ids,
    resolve_harness_id,
    validate_known,
)


_SUCCEEDED = "Le harnais a terminé la tâche."
_FAILED = "Le harnais a échoué."
_UNFINISHED = "Le harnais n'a pas terminé la tâche."


class HarnessExecutionAdapter:
    """Implémentation du port d'exécution des contrats.

    Le transport est injecté. Aucune attente n'est faite entre le démarrage
    et l'interrogation.
    """

    def __init__(
        self,
        transport: object,
        *,
        authorization: Authorization,
        default_harness: str = DEFAULT_HARNESS_ID,
        known: frozenset[str] | None = None,
        credit_limited: bool = True,
    ) -> None:
        if not isinstance(authorization, Authorization):
            raise HarnessRefusedError()
        if type(credit_limited) is not bool:
            raise HarnessRefusedError()
        registry = validate_known(known_harness_ids() if known is None else known)
        if default_harness not in registry:
            raise HarnessRefusedError()
        self._port = HarnessPort(transport)
        self._authorization = authorization
        self._default_harness = default_harness
        self._known = registry
        self._credit_limited = credit_limited

    def __repr__(self) -> str:
        return (
            f"HarnessExecutionAdapter(default_harness={self._default_harness!r}, "
            f"credit_limited={self._credit_limited!r})"
        )

    @property
    def name(self) -> str:
        return "harnais"

    def execute(self, request: ExecutionRequest) -> ExecutionResult:
        if not isinstance(request, ExecutionRequest):
            raise InvalidContractError(
                "Le paramètre 'request' doit être une instance de ExecutionRequest."
            )
        labels = request.mission.labels
        harness_id = resolve_harness_id(
            labels,
            default=self._default_harness,
            known=self._known,
        )
        task = Task(
            harness_id=harness_id,
            issue_number=request.mission.issue.number,
            branch=request.branch,
            base_branch=request.base_branch,
            title=request.mission.title,
            body=request.mission.body,
            author=AuthorAssignment(
                route=author_route(labels, credit_limited=self._credit_limited)
            ),
            reviewer=ReviewerAssignment(),
        )
        runtime = self._port.start(task, self._authorization)
        outcome = self._port.query(runtime)
        return _execution_result(request, outcome.status)


def _execution_result(
    request: ExecutionRequest,
    status: RuntimeStatus,
) -> ExecutionResult:
    if status is RuntimeStatus.SUCCEEDED:
        execution_status = ExecutionStatus.SUCCEEDED
        executed = True
        summary = _SUCCEEDED
    elif status is RuntimeStatus.FAILED:
        execution_status = ExecutionStatus.FAILED
        executed = False
        summary = _FAILED
    elif status is RuntimeStatus.CANCELLED:
        execution_status = ExecutionStatus.SKIPPED
        executed = False
        summary = _UNFINISHED
    else:
        raise HarnessRefusedError()
    return ExecutionResult(
        issue=request.mission.issue,
        status=execution_status,
        executed=executed,
        summary=summary,
        pull_request=None,
        verifications=(),
    )
