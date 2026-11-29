"""Observation et montée de palier.

Une montée d'un seul cran n'est admissible qu'après 10 fusions et 3 jours
réunis dans la même fenêtre, et seulement si une pull request de
gouvernance séparée porte un oui écrit. La décision n'applique jamais
la montée : le palier accordé reste le palier courant.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Literal

from brain_core.autonomy.errors import InvalidAutonomyError
from brain_core.autonomy.levels import AutonomyLevel, level_rank
from brain_core.autonomy.validation import (
    require_aware_datetime,
    require_opaque_reference,
    require_reason_tuple,
    require_strict_bool,
)


OBSERVATION_MIN_MERGES = 10
OBSERVATION_MIN_DAYS = 3


@dataclass(frozen=True)
class ObservedMerge:
    """Fusion déjà constatée, identifiée par une référence opaque."""

    reference: str
    at: datetime

    def __post_init__(self) -> None:
        require_opaque_reference(self.reference, field_name="reference")
        require_aware_datetime(self.at, field_name="at")


@dataclass(frozen=True)
class GovernancePullRequest:
    """Pull request de gouvernance distincte d'une fusion de travail.

    ``owner_approved`` est fourni par l'appelant. Il n'est jamais déduit.
    """

    reference: str
    owner_approved: bool = False

    def __post_init__(self) -> None:
        require_opaque_reference(self.reference, field_name="reference")
        require_strict_bool(self.owner_approved, field_name="owner_approved")


@dataclass(frozen=True)
class LevelRiseRequest:
    """Demande d'examen d'une montée. Elle ne change aucun palier."""

    current_level: AutonomyLevel
    requested_level: AutonomyLevel
    observation_started_at: datetime
    evaluated_at: datetime
    merges: tuple[ObservedMerge, ...] = ()
    governance_pull_request: GovernancePullRequest | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.current_level, AutonomyLevel):
            raise InvalidAutonomyError(
                "Le champ 'current_level' doit être un palier A0, A1, A2 ou A3."
            )
        if not isinstance(self.requested_level, AutonomyLevel):
            raise InvalidAutonomyError(
                "Le champ 'requested_level' doit être un palier A0, A1, A2 ou A3."
            )
        require_aware_datetime(
            self.observation_started_at,
            field_name="observation_started_at",
        )
        require_aware_datetime(self.evaluated_at, field_name="evaluated_at")
        if self.evaluated_at < self.observation_started_at:
            raise InvalidAutonomyError(
                "La fin d'observation ne peut pas précéder son début."
            )
        if not isinstance(self.merges, tuple) or not all(
            isinstance(item, ObservedMerge) for item in self.merges
        ):
            raise InvalidAutonomyError(
                "Le champ 'merges' doit être un tuple d'ObservedMerge."
            )
        references = [item.reference for item in self.merges]
        if len(references) != len(set(references)):
            raise InvalidAutonomyError(
                "Chaque fusion observée doit porter une référence distincte."
            )
        if self.governance_pull_request is not None and not isinstance(
            self.governance_pull_request, GovernancePullRequest
        ):
            raise InvalidAutonomyError(
                "Le champ 'governance_pull_request' doit être une "
                "GovernancePullRequest ou None."
            )


@dataclass(frozen=True)
class LevelRiseDecision:
    """Résultat d'examen d'une montée.

    ``applied`` vaut toujours faux et ``granted_level`` reste le palier
    courant, que la montée soit admissible ou non.
    """

    current_level: AutonomyLevel
    requested_level: AutonomyLevel
    granted_level: AutonomyLevel
    eligible: bool
    applied: Literal[False] = False
    reasons: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if not isinstance(self.current_level, AutonomyLevel):
            raise InvalidAutonomyError(
                "Le champ 'current_level' doit être un palier A0, A1, A2 ou A3."
            )
        if not isinstance(self.requested_level, AutonomyLevel):
            raise InvalidAutonomyError(
                "Le champ 'requested_level' doit être un palier A0, A1, A2 ou A3."
            )
        if not isinstance(self.granted_level, AutonomyLevel):
            raise InvalidAutonomyError(
                "Le champ 'granted_level' doit être un palier A0, A1, A2 ou A3."
            )
        if self.granted_level is not self.current_level:
            raise InvalidAutonomyError(
                "Une montée n'est jamais appliquée automatiquement."
            )
        if self.applied is not False:
            raise InvalidAutonomyError(
                "Une montée n'est jamais appliquée automatiquement."
            )
        require_strict_bool(self.eligible, field_name="eligible")
        require_reason_tuple(self.reasons)
        if self.eligible and self.reasons:
            raise InvalidAutonomyError(
                "Une montée admissible ne peut pas porter de motifs de refus."
            )
        if not self.eligible and not self.reasons:
            raise InvalidAutonomyError(
                "Un refus de montée doit indiquer au moins un motif."
            )


def evaluate_level_rise(request: LevelRiseRequest) -> LevelRiseDecision:
    """Examine une montée et ne l'applique pas.

    Les 10 fusions comptent seulement à l'intérieur de la fenêtre qui dure
    au moins 3 jours. Des fusions plus anciennes, hors de cette fenêtre, ne
    s'additionnent pas à l'attente. La pull request de gouvernance doit être
    présente, approuvée explicitement, et porter une autre référence que les
    fusions observées.
    """
    if not isinstance(request, LevelRiseRequest):
        raise InvalidAutonomyError(
            "Le paramètre 'request' doit être une instance de LevelRiseRequest."
        )

    reasons: list[str] = []
    current_rank = level_rank(request.current_level)
    requested_rank = level_rank(request.requested_level)
    if requested_rank <= current_rank:
        reasons.append("not_a_rise")
    elif requested_rank != current_rank + 1:
        reasons.append("rise_skips_level")

    duration = request.evaluated_at - request.observation_started_at
    if duration < timedelta(days=OBSERVATION_MIN_DAYS):
        reasons.append("observation_shorter_than_3_days")

    counted = [
        item
        for item in request.merges
        if request.observation_started_at <= item.at <= request.evaluated_at
    ]
    if len(counted) < OBSERVATION_MIN_MERGES:
        reasons.append("fewer_than_10_merges")

    governance = request.governance_pull_request
    if governance is None:
        reasons.append("governance_pull_request_missing")
    else:
        if not governance.owner_approved:
            reasons.append("governance_pull_request_not_approved")
        if any(item.reference == governance.reference for item in request.merges):
            reasons.append("governance_pull_request_not_separate")

    return LevelRiseDecision(
        current_level=request.current_level,
        requested_level=request.requested_level,
        granted_level=request.current_level,
        eligible=len(reasons) == 0,
        applied=False,
        reasons=tuple(reasons),
    )
