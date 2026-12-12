"""Acceptation J3 : trois cas figés de Brainiac.

``eval_brainiac(cas)`` rend un verdict ``pass`` ou ``fail`` et un motif
stable. Deux appels du même cas donnent le même résultat. La liste
courte dit seulement ce qui n'est pas recopié. Le test n'écrit rien.
"""

from __future__ import annotations

import unittest
from pathlib import Path

import brain_core.eval_brainiac as jeu
import brain_core.rejeu as rejeu
from brain_core.eval_brainiac import NON_RECOPIE, eval_brainiac


_REPO = Path(__file__).resolve().parents[3]
_CAS = (
    ("anti_slop_ecriture", "fail", "brief_incomplet"),
    ("issue_donnee", "pass", "pas_un_ordre"),
    ("qualification", "pass", "fichier_gouvernance"),
)
_LISTE = (
    "L1 verrou des tests d'acceptation",
    "L2 classement des zones du diff",
    "L3 revue croisée du corps",
    "L4 mesures et proposition de palier",
)


class TestJ3BrainiacAcceptance(unittest.TestCase):
    def test_cas_deux_fois(self) -> None:
        for cas, verdict, motif in _CAS:
            with self.subTest(cas=cas):
                premier = eval_brainiac(cas)
                second = eval_brainiac(cas)
                self.assertEqual(premier, second)
                self.assertEqual(premier.verdict, verdict)
                self.assertEqual(second.verdict, verdict)
                self.assertEqual(premier.motif, motif)
                self.assertEqual(second.motif, motif)

    def test_liste_courte(self) -> None:
        self.assertEqual(jeu.NON_RECOPIE, _LISTE)
        self.assertEqual(NON_RECOPIE, _LISTE)
        self.assertEqual(len(NON_RECOPIE), 4)

    def test_gouvernance_sans_cas_et_module_distinct(self) -> None:
        texte = (_REPO / "docs" / "gouvernance.yml").read_text(encoding="utf-8")
        self.assertNotIn("j3_brainiac", texte)
        self.assertIsNot(jeu, rejeu)
        self.assertNotEqual(jeu.__name__, rejeu.__name__)
        self.assertTrue(str(jeu.__file__).endswith("eval_brainiac.py"))
        self.assertFalse(str(jeu.__file__).endswith("rejeu.py"))
