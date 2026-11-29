"""Erreurs du domaine d'autonomie."""

from __future__ import annotations


class AutonomyError(Exception):
    """Erreur générique liée à une règle d'autonomie."""


class InvalidAutonomyError(AutonomyError, ValueError):
    """Levée lorsqu'une donnée viole un invariant d'autonomie."""
