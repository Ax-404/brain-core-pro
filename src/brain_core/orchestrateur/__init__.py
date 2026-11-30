"""Orchestrateur : un tick à partir d'une lecture, sans boucle et sans attente.

Aucun client de forge, aucun serveur et aucune écriture sur la forge
ne sont créés ici. L'exécution est déléguée à l'adaptateur injecté.
"""

from brain_core.orchestrateur.errors import (
    InvalidOrchestrateurError,
    OrchestrateurError,
)
from brain_core.orchestrateur.boucle import LoopPhase
from brain_core.orchestrateur.tick import Orchestrateur, TickOutcome, TickResult

__all__ = [
    "InvalidOrchestrateurError",
    "LoopPhase",
    "Orchestrateur",
    "OrchestrateurError",
    "TickOutcome",
    "TickResult",
]
