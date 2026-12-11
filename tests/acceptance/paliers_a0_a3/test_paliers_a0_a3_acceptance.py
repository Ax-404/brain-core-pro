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
    "Aucune clé n'est A3. Ce qu'A3 autorise en plus d'A2 n'est pas écrit.",
    (
        "docs/faits-durables.md dit que A2 reste refusé pour code. "
        "Le parseur accepte A0, A1 ou A2 pour cette clé. "
        "La phrase qui tient n'est pas tranchée."
    ),
    (
        "Tant que code est A0, rien n'est lancé. "
        "Les docs ne disent pas qu'A1 lance le harnais."
    ),
    (
        "Tant que approve est A0, add_comment n'est pas appelé. "
        "Les docs ne disent pas à quel palier l'appel devient permis."
    ),
    (
        "Le plafond de deux corrections automatiques, motif plafond_corrections, "
        "n'est rattaché à aucun palier."
    ),
    (
        "deploy, policy_change, scope_change et mission_launch restent A0, "
        "et deploys reste faux. "
        "Ce qu'un palier effectif plus haut changerait pour ces actions n'est pas écrit."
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
