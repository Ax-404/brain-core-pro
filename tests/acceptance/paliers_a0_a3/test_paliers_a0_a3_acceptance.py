"""Acceptation du cadre des paliers A0 à A3.

Le test lit le dépôt. Il n'écrit aucun fichier.
"""

from __future__ import annotations

import unittest
from pathlib import Path

from brain_core.autonomy import AutonomyLevel, effective_level, evaluate_mission_launch


_REPO = Path(__file__).resolve().parents[3]
_DOCUMENT = _REPO / "docs" / "paliers-a0-a3.md"
_GOUVERNANCE = _REPO / "docs" / "gouvernance.yml"
_POLITIQUE = _REPO / "docs" / "politique-autonomie.yml"

_DECISIONS = (
    "A3 n'ajoute aucune action. C'est un plafond.",
    (
        "code s'arrête à A1. A2 reste la fusion, pour Agent Git CI seulement, "
        "et le module ne fusionne pas."
    ),
    (
        "A1 lance le harnais. C'est déjà le cas parce que code est A1. "
        "mission_launch reste A0. L'auteur d'une mission reste le propriétaire."
    ),
    "approve reste A0. add_comment n'est pas appelé.",
    "Le plafond de deux corrections, motif plafond_corrections, reste hors palier.",
    (
        "deploy, policy_change, scope_change et mission_launch restent A0. "
        "deploys reste faux. "
        "La montée du palier effectif vers A2 ou A3 est dite par Axel, "
        "ou Axel dit à Grok Bot de la transmettre à Brainiac. "
        "Le document ne donne pas ce mot à Brainiac ni à un agent."
    ),
)


def _cles(texte: str) -> dict[str, str]:
    trouve: dict[str, str] = {}
    for raw in texte.splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or ":" not in line:
            continue
        key, value = line.split(":", 1)
        trouve[key.strip()] = value.strip()
    return trouve


class TestPaliersA0A3(unittest.TestCase):
    def test_gouvernance_ne_liste_pas_le_document(self) -> None:
        texte = _GOUVERNANCE.read_text(encoding="utf-8")
        self.assertNotIn("docs/paliers-a0-a3.md", texte)

    def test_politique_conserve_les_paliers_ecrits(self) -> None:
        cles = _cles(_POLITIQUE.read_text(encoding="utf-8"))
        self.assertEqual(cles["palier_par_defaut"], "A0")
        self.assertEqual(cles["auto_merge"], "false")
        self.assertEqual(cles["code"], "A1")
        self.assertEqual(cles["merge"], "A2")

    def test_lancement_reste_en_a0(self) -> None:
        decision = evaluate_mission_launch()
        self.assertIs(decision.level, AutonomyLevel.A0)
        self.assertIs(decision.promoted, False)

    def test_effectif_sans_politique_est_a0(self) -> None:
        niveau = effective_level()
        self.assertIs(niveau.effective, AutonomyLevel.A0)

    def test_decisions_ouvertes_ne_sont_pas_appliquees(self) -> None:
        texte = _DOCUMENT.read_text(encoding="utf-8")
        for phrase in _DECISIONS:
            self.assertIn(phrase, texte)
        self.assertIn("Aucune n'est appliquée.", texte)
