"""Erreurs du paquet de contrats de la boucle."""

from __future__ import annotations


class ContractError(Exception):
    """Erreur générique liée au non-respect d'un contrat."""


class InvalidContractError(ContractError, ValueError):
    """Levée lorsqu'une donnée viole les invariants d'un contrat."""
