"""Lecture de la forge active unique depuis l'environnement.

Aucune fonction de bascule n'est fournie : le changement de forge est manuel
et nécessite un accord écrit du propriétaire.
"""

from __future__ import annotations

import os
from collections.abc import Mapping
from typing import Literal


FORGE_ACTIVE_ENV_VAR = "FORGE_ACTIVE"
DEFAULT_ACTIVE_FORGE: Literal["github"] = "github"
VALID_FORGES = frozenset({"github", "gitea"})

ActiveForge = Literal["github", "gitea"]


class InvalidActiveForgeError(ValueError):
    """Levée lorsque la variable FORGE_ACTIVE contient une valeur non autorisée."""


def get_active_forge(environ: Mapping[str, str] | None = None) -> ActiveForge:
    """Lit ``FORGE_ACTIVE`` et retourne ``'github'`` (défaut) ou ``'gitea'``."""
    env = os.environ if environ is None else environ
    raw_value = env.get(FORGE_ACTIVE_ENV_VAR)
    if raw_value is None:
        return DEFAULT_ACTIVE_FORGE
    normalized = raw_value.strip()
    if normalized not in VALID_FORGES:
        raise InvalidActiveForgeError(
            f"Valeur invalide pour {FORGE_ACTIVE_ENV_VAR} : {raw_value!r}. "
            "Seules les valeurs 'github' et 'gitea' sont autorisées."
        )
    return normalized  # type: ignore[return-value]
