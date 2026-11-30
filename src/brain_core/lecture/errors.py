"""Erreurs de la lecture périodique."""

from __future__ import annotations


class LectureError(Exception):
    """Erreur générique de la lecture périodique."""


class InvalidLectureError(LectureError, ValueError):
    """Levée lorsqu'un argument de lecture est invalide."""


class ForgeReadError(LectureError):
    """Levée lorsque la réponse de la forge ne peut pas être lue.

    Le message reste fixe : le texte renvoyé par la forge n'est pas recopié.
    """

    def __init__(self) -> None:
        super().__init__("La lecture de la forge a échoué.")
