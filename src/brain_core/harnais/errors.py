"""Erreurs du harnais."""

from __future__ import annotations


class HarnessError(Exception):
    """Erreur générique du harnais."""


class HarnessRefusedError(HarnessError, ValueError):
    """Levée lorsqu'un harnais, un routage ou un transport est refusé.

    Le message reste fixe : il ne recopie ni jeton, ni texte d'issue, ni modèle.
    """

    def __init__(self) -> None:
        super().__init__("Le harnais a refusé la demande.")
