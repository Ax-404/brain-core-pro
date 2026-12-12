"""Acceptation de la grille revue OWASP.

Le test lit le dépôt. Il n'écrit aucun fichier.
"""

from __future__ import annotations

import unittest
from pathlib import Path


_REPO = Path(__file__).resolve().parents[3]
_GRILLE = _REPO / "docs" / "grille-relecteur.md"
_GOUVERNANCE = _REPO / "docs" / "gouvernance.yml"

_PHRASES = (
    "Entrées non fiables. Catégorie : injection de prompt. Le constat est déjà celui de la section 5.",
    "Injection SQL et shell. Catégorie Top 10 : Injection. Le constat est déjà celui de la section 5.",
    "Droits minimaux. Catégorie : droit d'accès minimal. Le constat est déjà celui de la section 5.",
    "Secrets. Catégorie : secret. Le constat est déjà celui de la section 5.",
    "Dépendances. Catégorie : dépendance épinglée. Le constat est déjà celui de la section 5.",
    "Journaux. Catégorie : journal sans donnée sensible. Le constat est déjà celui de la section 5.",
    (
        "Une catégorie OWASP, ASVS ou Top 10 qui n'est pas déjà un constat "
        "de la section 5, ni d'un fichier de ce dépôt, n'est pas nommée."
    ),
    "Cette fiche n'exige aucun scan externe payant.",
    "Elle ne contient pas de secret.",
    "Elle n'ajoute ni ruleset ni contrôle obligatoire.",
)

_NOMS = ("password", "passwd", "mot_de_passe", "mot de passe")


def _mot_de_passe_assigne(texte: str) -> bool:
    for ligne in texte.splitlines():
        if _ligne_assigne(ligne.casefold()):
            return True
    return False


def _ligne_assigne(ligne: str) -> bool:
    for nom in _NOMS:
        debut = 0
        while True:
            index = ligne.find(nom, debut)
            if index < 0:
                break
            if _suite_assignee(ligne[index + len(nom) :]):
                return True
            debut = index + len(nom)
    return False


def _suite_assignee(reste: str) -> bool:
    reste = reste.lstrip(" \t")
    if not reste.startswith(("=", ":")):
        return False
    valeur = reste[1:].lstrip(" \t")
    if valeur == "":
        return False
    return not valeur.startswith(("none", "null", "false", "true", '""', "''"))


class TestGrilleOwasp(unittest.TestCase):
    def test_phrases_et_refus_du_scan(self) -> None:
        grille = _GRILLE.read_text(encoding="utf-8")
        for phrase in _PHRASES:
            self.assertEqual(grille.count(phrase), 1)

    def test_grille_sans_secret(self) -> None:
        grille = _GRILLE.read_text(encoding="utf-8")
        self.assertNotIn(":" + "//", grille)
        self.assertIs(_mot_de_passe_assigne(grille), False)

    def test_gouvernance_garde_la_grille(self) -> None:
        texte = _GOUVERNANCE.read_text(encoding="utf-8")
        self.assertIn("docs/grille-relecteur.md", texte)
        self.assertNotIn("grille_owasp", texte)
