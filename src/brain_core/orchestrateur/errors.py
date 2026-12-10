"""Erreurs de l'orchestrateur."""

from __future__ import annotations


class OrchestrateurError(Exception):
    """Erreur générique de l'orchestrateur."""


class InvalidOrchestrateurError(OrchestrateurError, ValueError):
    """Levée lorsqu'un argument du tick est invalide."""


class MissingRuntimeIdError(InvalidOrchestrateurError):
    """Boucle en exécution sans identifiant de tâche : reprise refusée."""
