"""Coupe-circuit d'autonomie.

Enclenché, il impose A0 et exige une référence. Au repos, il n'ajoute pas
de contrainte en dessous de A3.
"""

from __future__ import annotations

from dataclasses import dataclass

from brain_core.autonomy.errors import InvalidAutonomyError
from brain_core.autonomy.levels import UNCONSTRAINED_LEVEL, AutonomyLevel
from brain_core.autonomy.validation import require_opaque_reference, require_strict_bool


@dataclass(frozen=True)
class CircuitBreaker:
    """État du coupe-circuit. Le repos est la valeur par défaut."""

    engaged: bool = False
    reference: str | None = None

    def __post_init__(self) -> None:
        require_strict_bool(self.engaged, field_name="engaged")
        if self.engaged or self.reference is not None:
            require_opaque_reference(self.reference, field_name="reference")


def circuit_level(circuit: CircuitBreaker | None = None) -> AutonomyLevel:
    """Plafond imposé par le coupe-circuit."""
    if circuit is None:
        circuit = CircuitBreaker()
    if not isinstance(circuit, CircuitBreaker):
        raise InvalidAutonomyError(
            "Le coupe-circuit doit être une instance de CircuitBreaker."
        )
    if circuit.engaged:
        return AutonomyLevel.A0
    return UNCONSTRAINED_LEVEL
