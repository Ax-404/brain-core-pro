"""Erreurs du paquet de persistance PostgreSQL."""

from __future__ import annotations


class PersistenceError(Exception):
    """Erreur générique de la couche de persistance."""


class ConfigurationError(PersistenceError, ValueError):
    """Levée lorsque la configuration PostgreSQL est absente ou invalide."""


class InvalidPersistenceDataError(PersistenceError, ValueError):
    """Levée lorsqu'une donnée à persister viole un invariant."""


class MigrationError(PersistenceError):
    """Erreur lors du chargement, de l'application ou de l'annulation d'une migration."""


class MigrationChecksumError(MigrationError):
    """Levée lorsque l'empreinte d'une migration déjà appliquée a divergé."""
