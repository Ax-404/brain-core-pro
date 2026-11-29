"""Palier effectif.

Le palier effectif est le plus bas entre la politique, l'incident et le
coupe-circuit. Aucune des trois sources ne peut relever les autres.
"""

from __future__ import annotations

from dataclasses import dataclass

from brain_core.autonomy.circuit import CircuitBreaker, circuit_level
from brain_core.autonomy.errors import InvalidAutonomyError
from brain_core.autonomy.incidents import Incident, incident_level
from brain_core.autonomy.levels import AutonomyLevel, lowest_level
from brain_core.autonomy.policy import AutonomyPolicy


@dataclass(frozen=True)
class EffectiveLevel:
    """Décomposition du palier effectif et des trois plafonds comparés."""

    policy: AutonomyLevel
    incident: AutonomyLevel
    circuit: AutonomyLevel
    effective: AutonomyLevel

    def __post_init__(self) -> None:
        for field_name in ("policy", "incident", "circuit", "effective"):
            if not isinstance(getattr(self, field_name), AutonomyLevel):
                raise InvalidAutonomyError(
                    f"Le champ {field_name!r} doit être un palier A0, A1, A2 ou A3."
                )
        if self.effective is not lowest_level(self.policy, self.incident, self.circuit):
            raise InvalidAutonomyError(
                "Le palier effectif doit être le plus bas des trois plafonds."
            )


def effective_level(
    policy: AutonomyPolicy | None = None,
    *,
    incidents: tuple[Incident, ...] = (),
    circuit: CircuitBreaker | None = None,
) -> EffectiveLevel:
    """Calcule le palier effectif sans rien modifier.

    Sans politique fournie, le départ est A0. Un incident actif ou un
    coupe-circuit enclenché abaisse le résultat immédiatement.
    """
    if policy is None:
        policy = AutonomyPolicy()
    elif not isinstance(policy, AutonomyPolicy):
        raise InvalidAutonomyError(
            "La politique doit être une instance d'AutonomyPolicy."
        )
    if circuit is None:
        circuit = CircuitBreaker()
    elif not isinstance(circuit, CircuitBreaker):
        raise InvalidAutonomyError(
            "Le coupe-circuit doit être une instance de CircuitBreaker."
        )

    policy_ceiling = policy.level
    incident_ceiling = incident_level(incidents)
    circuit_ceiling = circuit_level(circuit)
    return EffectiveLevel(
        policy=policy_ceiling,
        incident=incident_ceiling,
        circuit=circuit_ceiling,
        effective=lowest_level(policy_ceiling, incident_ceiling, circuit_ceiling),
    )
