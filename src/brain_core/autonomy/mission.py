"""Lancement de mission.

Quel que soit le palier effectif, le lancement reste en A0. Il ne promeut
pas la mission au plafond de la politique.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from brain_core.autonomy.circuit import Interrupteur
from brain_core.autonomy.effective import effective_level
from brain_core.autonomy.errors import InvalidAutonomyError
from brain_core.autonomy.incidents import Incident
from brain_core.autonomy.levels import DEFAULT_AUTONOMY_LEVEL, AutonomyLevel
from brain_core.autonomy.policy import AutonomyPolicy


@dataclass(frozen=True)
class MissionLaunchDecision:
    """Décision de lancement. Le palier de lancement est toujours A0."""

    level: AutonomyLevel
    effective: AutonomyLevel
    promoted: Literal[False] = False

    def __post_init__(self) -> None:
        if self.level is not DEFAULT_AUTONOMY_LEVEL:
            raise InvalidAutonomyError("Le lancement de mission reste au palier A0.")
        if not isinstance(self.effective, AutonomyLevel):
            raise InvalidAutonomyError(
                "Le champ 'effective' doit être un palier A0, A1, A2 ou A3."
            )
        if self.promoted is not False:
            raise InvalidAutonomyError("Le lancement de mission ne monte pas de palier.")


def evaluate_mission_launch(
    policy: AutonomyPolicy | None = None,
    *,
    incidents: tuple[Incident, ...] = (),
    interrupteur: Interrupteur | None = None,
) -> MissionLaunchDecision:
    """Fixe le lancement en A0, sans reprendre un palier effectif plus haut."""
    snapshot = effective_level(policy, incidents=incidents, interrupteur=interrupteur)
    return MissionLaunchDecision(
        level=DEFAULT_AUTONOMY_LEVEL,
        effective=snapshot.effective,
        promoted=False,
    )
