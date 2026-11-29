"""Incidents et baisse automatique.

Un incident actif impose immédiatement son plafond. Aucune pull request
de gouvernance n'est exigée pour abaisser le palier. Un incident inactif
ne contribue plus à la baisse.
"""

from __future__ import annotations

from dataclasses import dataclass

from brain_core.autonomy.errors import InvalidAutonomyError
from brain_core.autonomy.levels import (
    UNCONSTRAINED_LEVEL,
    AutonomyLevel,
    level_rank,
    lowest_level,
)
from brain_core.autonomy.validation import (
    require_non_empty_str,
    require_opaque_reference,
    require_strict_bool,
)


@dataclass(frozen=True)
class Incident:
    """Incident référencé qui abaisse le plafond autorisé."""

    reference: str
    ceiling: AutonomyLevel
    summary: str
    active: bool = True

    def __post_init__(self) -> None:
        require_opaque_reference(self.reference, field_name="reference")
        if not isinstance(self.ceiling, AutonomyLevel):
            raise InvalidAutonomyError(
                "Le champ 'ceiling' doit être un palier A0, A1, A2 ou A3."
            )
        if level_rank(self.ceiling) >= level_rank(AutonomyLevel.A3):
            raise InvalidAutonomyError(
                "Un incident doit imposer un palier A0, A1 ou A2."
            )
        require_non_empty_str(self.summary, field_name="summary")
        require_strict_bool(self.active, field_name="active")


def incident_level(incidents: tuple[Incident, ...] = ()) -> AutonomyLevel:
    """Plafond issu des incidents actifs, ou A3 s'il n'y en a aucun."""
    if not isinstance(incidents, tuple) or not all(
        isinstance(item, Incident) for item in incidents
    ):
        raise InvalidAutonomyError(
            "Les incidents doivent être un tuple d'Incident."
        )
    active = tuple(item for item in incidents if item.active)
    if not active:
        return UNCONSTRAINED_LEVEL
    return lowest_level(*(item.ceiling for item in active))
