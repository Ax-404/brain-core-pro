"""Paliers d'autonomie A0, A1, A2 et A3.

Tout départ se fait en A0. L'ordre est total : A0 est le plus bas, A3 le plus haut.
"""

from __future__ import annotations

from enum import StrEnum

from brain_core.autonomy.errors import InvalidAutonomyError


class AutonomyLevel(StrEnum):
    """Palier d'autonomie autorisé."""

    A0 = "A0"
    A1 = "A1"
    A2 = "A2"
    A3 = "A3"


DEFAULT_AUTONOMY_LEVEL = AutonomyLevel.A0
UNCONSTRAINED_LEVEL = AutonomyLevel.A3

_RANK = {
    AutonomyLevel.A0: 0,
    AutonomyLevel.A1: 1,
    AutonomyLevel.A2: 2,
    AutonomyLevel.A3: 3,
}


def level_rank(level: AutonomyLevel) -> int:
    """Retourne le rang d'un palier, A0 étant le plus bas."""
    if not isinstance(level, AutonomyLevel):
        raise InvalidAutonomyError("Le palier doit être A0, A1, A2 ou A3.")
    return _RANK[level]


def lowest_level(*levels: AutonomyLevel) -> AutonomyLevel:
    """Retourne le palier le plus bas parmi ceux fournis."""
    if not levels:
        raise InvalidAutonomyError("Au moins un palier est requis.")
    return min(levels, key=level_rank)
