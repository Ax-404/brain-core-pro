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

_MISSION_GO_OWNER = "Ax" + "-404"
_PLANNED_BRAINIAC_LOGIN = "brain-brainiac[bot]"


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


def allowed_mission_go_actors(*, effective: AutonomyLevel) -> frozenset[str]:
    """Logins autorisés à poser ``brain/mission-go`` selon le palier effectif."""
    if not isinstance(effective, AutonomyLevel):
        raise InvalidAutonomyError(
            "Le palier effectif doit être un palier A0, A1, A2 ou A3."
        )
    if effective in (AutonomyLevel.A0, AutonomyLevel.A1):
        return frozenset({_MISSION_GO_OWNER})
    return frozenset({_MISSION_GO_OWNER, _PLANNED_BRAINIAC_LOGIN})


def authorize_mission_go_actor(actor: str, *, effective: AutonomyLevel) -> bool:
    """Indique si ``actor`` peut poser ``brain/mission-go`` à ce palier."""
    if not isinstance(actor, str) or not actor.strip():
        return False
    return actor.strip() in allowed_mission_go_actors(effective=effective)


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
