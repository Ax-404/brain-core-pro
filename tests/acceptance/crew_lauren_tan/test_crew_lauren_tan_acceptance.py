"""Acceptation du cadre du jalon Lauren Tan.

Le test lit le dépôt. Il n'écrit aucun fichier.
"""

from __future__ import annotations

import unittest
from pathlib import Path


_REPO = Path(__file__).resolve().parents[3]
_DOCUMENT = _REPO / "docs" / "crew-lauren-tan.md"
_GOUVERNANCE = _REPO / "docs" / "gouvernance.yml"

_DECISIONS = (
    (
        "Aucune pratique attribuée à Lauren Tan n'est écrite dans ce dépôt, "
        "hors le titre du jalon. Ce document n'introduit pas de source externe. "
        "Adopter une source, et laquelle, reste à Axel."
    ),
    "Ce qu'un crew ajouterait aux rôles déjà écrits n'est pas écrit.",
    (
        "Le plan nomme rôles, relais et revue. "
        "Aucun relais n'est défini. Aucune revue nouvelle n'est définie."
    ),
    (
        "Implémenter un crew, installer un outil, ou changer les règles de forge "
        "reste ouvert. Ce document ne le fait pas."
    ),
)


class TestCrewLaurenTan(unittest.TestCase):
    def test_gouvernance_ne_liste_pas_le_document(self) -> None:
        texte = _GOUVERNANCE.read_text(encoding="utf-8")
        self.assertNotIn("docs/crew-lauren-tan.md", texte)

    def test_document_cadre_les_decisions_sans_les_appliquer(self) -> None:
        texte = _DOCUMENT.read_text(encoding="utf-8")
        for phrase in _DECISIONS:
            self.assertIn(phrase, texte)
        self.assertIn("Aucune n'est appliquée.", texte)
        self.assertIn("Il n'installe rien.", texte)
        self.assertIn("La pratique n'est pas dans ce dépôt.", texte)
