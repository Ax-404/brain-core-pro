"""Boucle déterministe : autorisation, exécution, vérification, clôture.

Un tick avance d'une étape. Une seule boucle non terminée existe à la fois.
La clôture est refusée sans vérification, et elle ne ferme pas l'issue.
Cette clôture termine la boucle : la mission est libérée.
Le texte d'une issue reste une donnée.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass, replace
from enum import StrEnum

from brain_core.contracts import (
    ClosureProof,
    ExecutionResult,
    ExecutionStatus,
    IssueRef,
    Mission,
    VerificationEvidence,
    VerificationOutcome,
    evaluate_closure_proof,
)
from brain_core.orchestrateur.errors import InvalidOrchestrateurError, MissingRuntimeIdError


class LoopPhase(StrEnum):
    """Étape courante d'une boucle non terminée, ou sa clôture."""

    AUTHORIZATION = "authorization"
    EXECUTION = "execution"
    VERIFICATION = "verification"
    CLOSURE = "closure"


_PHASES = frozenset(phase.value for phase in LoopPhase)


@dataclass
class OpenLoop:
    """État d'une boucle. Une boucle terminée ne reste pas ouverte."""

    mission: Mission
    phase: LoopPhase
    verification_passed: bool = False
    execution: ExecutionResult | None = None
    finished: bool = False
    summary: str = ""
    runtime_id: str | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.mission, Mission):
            raise InvalidOrchestrateurError("La boucle exige une mission.")
        if not isinstance(self.phase, LoopPhase):
            raise InvalidOrchestrateurError("L'étape de la boucle est invalide.")
        if type(self.verification_passed) is not bool or type(self.finished) is not bool:
            raise InvalidOrchestrateurError("L'état de la boucle est invalide.")
        if self.execution is not None and not isinstance(self.execution, ExecutionResult):
            raise InvalidOrchestrateurError("Le résultat d'exécution de la boucle est invalide.")
        if not isinstance(self.summary, str):
            raise InvalidOrchestrateurError("Le résumé de la boucle est invalide.")
        if self.runtime_id is not None and (
            not isinstance(self.runtime_id, str)
            or not self.runtime_id.strip()
            or self.runtime_id != self.runtime_id.strip()
        ):
            raise InvalidOrchestrateurError("L'identifiant de tâche de la boucle est invalide.")


def begin(mission: Mission) -> OpenLoop:
    """Ouvre la boucle sur l'autorisation, sans appeler l'adaptateur."""
    return OpenLoop(
        mission=mission,
        phase=LoopPhase.AUTHORIZATION,
        summary="Autorisation de la mission.",
    )


def _after_execute(
    current: OpenLoop,
    result: ExecutionResult,
) -> tuple[OpenLoop, ExecutionResult | None]:
    """Garde la boucle ouverte tant que la tâche n'est pas terminée."""
    if result.in_progress:
        return (
            replace(
                current,
                phase=LoopPhase.EXECUTION,
                execution=None,
                runtime_id=result.runtime_id,
                summary="Tâche en cours.",
            ),
            None,
        )
    return (
        replace(
            current,
            phase=LoopPhase.EXECUTION,
            execution=result,
            runtime_id=result.runtime_id or current.runtime_id,
            summary="Exécution de la mission.",
        ),
        result,
    )


def advance(
    loop: OpenLoop,
    mission: Mission,
    execute: Callable[[Mission], ExecutionResult],
) -> tuple[OpenLoop, ExecutionResult | None]:
    """Avance d'exactement une étape. L'adaptateur n'est appelé qu'à l'exécution."""
    current = replace(loop, mission=mission)
    if current.finished:
        raise InvalidOrchestrateurError("Une boucle terminée n'avance plus.")
    if (
        current.phase is LoopPhase.EXECUTION
        and current.execution is None
        and not current.runtime_id
    ):
        raise MissingRuntimeIdError(
            "La boucle en exécution ne porte pas d'identifiant de tâche."
        )
    if current.phase is LoopPhase.AUTHORIZATION:
        return _after_execute(current, execute(mission))
    if (
        current.phase is LoopPhase.EXECUTION
        and current.runtime_id
        and current.execution is None
    ):
        loop_after, execution = _after_execute(current, execute(mission))
        if loop_after.execution is not None and not loop_after.execution.in_progress:
            passed = _verification_passed(loop_after.execution)
            loop_after = replace(
                loop_after,
                phase=LoopPhase.VERIFICATION,
                verification_passed=passed,
                summary="Vérification de l'exécution.",
            )
            execution = None
        return loop_after, execution
    if current.phase is LoopPhase.EXECUTION:
        passed = _verification_passed(current.execution)
        return (
            replace(
                current,
                phase=LoopPhase.VERIFICATION,
                verification_passed=passed,
                summary="Vérification de l'exécution.",
            ),
            None,
        )
    if current.phase is LoopPhase.VERIFICATION:
        decision = _closure_decision(current)
        if not decision.valid:
            return (
                replace(
                    current,
                    phase=LoopPhase.CLOSURE,
                    verification_passed=False,
                    finished=True,
                    summary="Clôture refusée sans vérification.",
                ),
                None,
            )
        return (
            replace(
                current,
                phase=LoopPhase.CLOSURE,
                finished=True,
                summary="Clôture enregistrée sans fermeture.",
            ),
            None,
        )
    return (
        replace(
            current,
            finished=True,
            summary="Clôture refusée sans vérification.",
        ),
        None,
    )


def loop_from_saved(raw: Mapping[str, object]) -> OpenLoop:
    """Reconstruit une boucle non terminée à partir de l'état enregistré."""
    phase_name = raw.get("phase")
    if not isinstance(phase_name, str) or phase_name not in _PHASES:
        raise InvalidOrchestrateurError("L'étape enregistrée est invalide.")
    mission = _mission_from_saved(raw)
    execution = _execution_from_saved(mission, raw)
    passed = raw.get("verification_passed")
    if type(passed) is not bool:
        raise InvalidOrchestrateurError("La vérification enregistrée est invalide.")
    summary = raw.get("summary")
    if not isinstance(summary, str):
        raise InvalidOrchestrateurError("Le résumé enregistré est invalide.")
    runtime_id = raw.get("runtime_id")
    if runtime_id is not None and (
        not isinstance(runtime_id, str) or not runtime_id.strip() or runtime_id != runtime_id.strip()
    ):
        raise InvalidOrchestrateurError("L'identifiant de tâche enregistré est invalide.")
    return OpenLoop(
        mission=mission,
        phase=LoopPhase(phase_name),
        verification_passed=passed,
        execution=execution,
        finished=False,
        summary=summary,
        runtime_id=runtime_id if isinstance(runtime_id, str) else None,
    )


def loop_payload(loop: OpenLoop) -> dict[str, object]:
    """Projection enregistrable, sans jeton et sans adresse."""
    execution = loop.execution
    return {
        "repository": loop.mission.issue.repository,
        "issue_number": loop.mission.issue.number,
        "title": loop.mission.title,
        "body": loop.mission.body,
        "author": loop.mission.author,
        "labels": loop.mission.labels,
        "phase": loop.phase.value,
        "verification_passed": loop.verification_passed,
        "finished": loop.finished,
        "execution_status": None if execution is None else execution.status.value,
        "executed": False if execution is None else execution.executed,
        "execution_summary": None if execution is None else execution.summary,
        "verifications": _verification_payload(execution),
        "summary": loop.summary,
        "runtime_id": loop.runtime_id,
    }


def _verification_payload(
    execution: ExecutionResult | None,
) -> tuple[dict[str, str], ...]:
    if execution is None:
        return ()
    return tuple(
        {
            "check_name": item.check_name,
            "outcome": item.outcome.value,
            "summary": item.summary,
        }
        for item in execution.verifications
    )


def _verifications_from_saved(raw: Mapping[str, object]) -> tuple[VerificationEvidence, ...]:
    items = raw.get("verifications", ())
    if not isinstance(items, tuple):
        raise InvalidOrchestrateurError("Les vérifications enregistrées sont invalides.")
    built: list[VerificationEvidence] = []
    for item in items:
        if not isinstance(item, Mapping):
            raise InvalidOrchestrateurError("Les vérifications enregistrées sont invalides.")
        check_name = item.get("check_name")
        outcome_name = item.get("outcome")
        summary = item.get("summary")
        if (
            not isinstance(check_name, str)
            or not check_name.strip()
            or not isinstance(outcome_name, str)
            or not isinstance(summary, str)
            or not summary.strip()
        ):
            raise InvalidOrchestrateurError("Les vérifications enregistrées sont invalides.")
        try:
            outcome = VerificationOutcome(outcome_name)
        except ValueError as exc:
            raise InvalidOrchestrateurError(
                "Les vérifications enregistrées sont invalides."
            ) from exc
        built.append(
            VerificationEvidence(
                check_name=check_name,
                outcome=outcome,
                summary=summary,
            )
        )
    return tuple(built)


def _verification_passed(result: ExecutionResult | None) -> bool:
    if result is None or not result.verifications:
        return False
    return all(item.passed for item in result.verifications)


def _closure_decision(loop: OpenLoop):
    execution = loop.execution
    summary = execution.summary if execution is not None else loop.summary
    if not summary.strip():
        summary = "Clôture refusée sans vérification."
    proof = ClosureProof(
        issue=loop.mission.issue,
        verifications=() if execution is None else execution.verifications,
        summary=summary,
    )
    return evaluate_closure_proof(proof)


def _mission_from_saved(raw: Mapping[str, object]) -> Mission:
    repository = raw.get("repository")
    number = raw.get("issue_number")
    title = raw.get("title")
    body = raw.get("body")
    author = raw.get("author")
    labels = raw.get("labels")
    if (
        not isinstance(repository, str)
        or type(number) is not int
        or not isinstance(title, str)
        or not isinstance(body, str)
        or not isinstance(author, str)
        or not isinstance(labels, tuple)
        or not all(isinstance(label, str) for label in labels)
    ):
        raise InvalidOrchestrateurError("La mission enregistrée est invalide.")
    return Mission(
        issue=IssueRef(repository=repository, number=number),
        title=title,
        body=body,
        author=author,
        labels=labels,
    )


def _execution_from_saved(mission: Mission, raw: Mapping[str, object]) -> ExecutionResult | None:
    status_name = raw.get("execution_status")
    if status_name is None:
        return None
    if not isinstance(status_name, str):
        raise InvalidOrchestrateurError("L'exécution enregistrée est invalide.")
    try:
        status = ExecutionStatus(status_name)
    except ValueError as exc:
        raise InvalidOrchestrateurError("L'exécution enregistrée est invalide.") from exc
    executed = raw.get("executed")
    summary = raw.get("execution_summary")
    if type(executed) is not bool or not isinstance(summary, str) or not summary.strip():
        raise InvalidOrchestrateurError("L'exécution enregistrée est invalide.")
    return ExecutionResult(
        issue=mission.issue,
        status=status,
        executed=executed,
        summary=summary,
        verifications=_verifications_from_saved(raw),
    )
