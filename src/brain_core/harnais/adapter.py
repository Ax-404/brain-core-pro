"""Adaptateur d'exécution branché sur le port de harnais.

``execute`` résout l'identifiant, lit le quota, puis appelle start et
query. Tant que la tâche est en création ou en cours, le résultat reste
ouvert et la lecture suivante interroge le même identifiant. Le résultat
rendu ne contient pas le modèle demandé au transport.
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
    Runtime,
    RuntimeStatus,
    Task,
)
from brain_core.harnais.routing import (
    DEFAULT_HARNESS_ID,
    HarnessRegistry,
    author_route,
    known_harness_ids,
    load_harness_registry,
    require_admissible_quota,
    resolve_harness_id,
    validate_known,
)
from brain_core.harnais.transports_injectes import IDENTIFIANTS_INJECTES, TransportInjecte


_SUCCEEDED = "Le harnais a terminé la tâche."
_FAILED = "Le harnais a échoué."
_STOPPED = "La tâche a été arrêtée."
_RUNNING = "La tâche est en cours."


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
        registry: HarnessRegistry | None = None,
    ) -> None:
        if not isinstance(authorization, Authorization):
            raise HarnessRefusedError()
        if type(credit_limited) is not bool:
            raise HarnessRefusedError()
        known_ids = validate_known(known_harness_ids() if known is None else known)
        if default_harness not in known_ids:
            raise HarnessRefusedError()
        self._port = HarnessPort(transport)
        self._authorization = authorization
        self._default_harness = default_harness
        self._known = known_ids
        self._credit_limited = credit_limited
        self._registry = registry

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
        default_id, entries = load_harness_registry(self._registry)
        harness_id = resolve_harness_id(
            labels,
            default=default_id,
            known=self._known,
        )
        require_admissible_quota(harness_id, entries)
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
        port = self._port
        if harness_id in IDENTIFIANTS_INJECTES:
            port = HarnessPort(TransportInjecte(harness_id))
        runtime = port.start(task, self._authorization)
        outcome = port.query(runtime)
        return _execution_result(request, outcome.status, runtime.runtime_id)

    def query_runtime(self, request: ExecutionRequest, runtime_id: str) -> ExecutionResult:
        """Interroge l'identifiant déjà retenu, sans créer de tâche ni envoyer de suivi."""
        if not isinstance(request, ExecutionRequest):
            raise InvalidContractError(
                "Le paramètre 'request' doit être une instance de ExecutionRequest."
            )
        runtime = Runtime(runtime_id=runtime_id, harness_id=self._default_harness)
        outcome = self._port.query(runtime)
        return _execution_result(request, outcome.status, runtime.runtime_id)


def _execution_result(
    request: ExecutionRequest,
    status: RuntimeStatus,
    runtime_id: str,
) -> ExecutionResult:
    if status is RuntimeStatus.RUNNING:
        return ExecutionResult(
            issue=request.mission.issue,
            status=ExecutionStatus.SKIPPED,
            executed=False,
            summary=_RUNNING,
            pull_request=None,
            verifications=(),
            runtime_id=runtime_id,
            in_progress=True,
        )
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
        summary = _STOPPED
    else:
        raise HarnessRefusedError()
    return ExecutionResult(
        issue=request.mission.issue,
        status=execution_status,
        executed=executed,
        summary=summary,
        pull_request=None,
        verifications=(),
        runtime_id=runtime_id,
        in_progress=False,
    )
