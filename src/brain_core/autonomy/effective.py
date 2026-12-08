"""Palier effectif.

Le palier effectif est le plus bas entre la politique, l'incident et
l'interrupteur. Aucune des trois sources ne peut relever les autres.
"""

from __future__ import annotations

from dataclasses import dataclass

from brain_core.autonomy.circuit import Interrupteur, interrupteur_level
from brain_core.autonomy.errors import InvalidAutonomyError
from brain_core.autonomy.incidents import Incident, incident_level
from brain_core.autonomy.levels import AutonomyLevel, lowest_level
from brain_core.autonomy.policy import AutonomyPolicy


@dataclass(frozen=True)
class EffectiveLevel:
    """Décomposition du palier effectif et des trois plafonds comparés."""

    policy: AutonomyLevel
    incident: AutonomyLevel
    interrupteur: AutonomyLevel
    effective: AutonomyLevel

    def __post_init__(self) -> None:
        for field_name in ("policy", "incident", "interrupteur", "effective"):
            if not isinstance(getattr(self, field_name), AutonomyLevel):
                raise InvalidAutonomyError(
                    f"Le champ {field_name!r} doit être un palier A0, A1, A2 ou A3."
                )
        if self.effective is not lowest_level(
            self.policy, self.incident, self.interrupteur
        ):
            raise InvalidAutonomyError(
                "Le palier effectif doit être le plus bas des trois plafonds."
            )


def effective_level(
    policy: AutonomyPolicy | None = None,
    *,
    incidents: tuple[Incident, ...] = (),
    interrupteur: Interrupteur | None = None,
) -> EffectiveLevel:
    """Calcule le palier effectif sans rien modifier.

    Sans politique fournie, le départ est A0. Un incident actif ou un
    interrupteur enclenché abaisse le résultat immédiatement.
    """
    if policy is None:
        policy = AutonomyPolicy()
    elif not isinstance(policy, AutonomyPolicy):
        raise InvalidAutonomyError(
            "La politique doit être une instance d'AutonomyPolicy."
        )
    if interrupteur is None:
        interrupteur = Interrupteur()
    elif not isinstance(interrupteur, Interrupteur):
        raise InvalidAutonomyError(
            "L'interrupteur doit être une instance de Interrupteur."
        )

    policy_ceiling = policy.level
    incident_ceiling = incident_level(incidents)
    interrupteur_ceiling = interrupteur_level(interrupteur)
    return EffectiveLevel(
        policy=policy_ceiling,
        incident=incident_ceiling,
        interrupteur=interrupteur_ceiling,
        effective=lowest_level(
            policy_ceiling, incident_ceiling, interrupteur_ceiling
        ),
    )
