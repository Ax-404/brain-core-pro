"""Unitaires compacts. Le détail des critères est l'acceptation G1."""

from __future__ import annotations

import dataclasses
import unittest

from brain_core.ci_tete import CommitConnu, JobCi, PreuveCi
from brain_core.eligibilite_gouvernance import (
    CONTEXTE,
    VERDICT_GIT,
    DossierFusion,
    Eligibilite,
    VerdictGitCi,
    juger,
    rendre,
)

_TETE = "a" * 40


def _dossier(chemin: str = "docs/politique.md") -> DossierFusion:
    fiche = "```fichiers\n" + chemin + "\n```\n"
    diff = (
        f"diff --git a/{chemin} b/{chemin}\n"
        f"--- a/{chemin}\n"
        f"+++ b/{chemin}\n"
        "@@ -1 +1 @@\n"
        "-avant\n"
        "+apres\n"
    )
    return DossierFusion(
        sur_main=True,
        fiche=fiche,
        chemins=(chemin,),
        diff=diff,
        palier="A3",
        tete=_TETE,
        preuve=PreuveCi(_TETE, (JobCi("test", "completed", "success"),)),
        connus=(CommitConnu(_TETE, ()),),
        demande="auteur-modele: fil-a\nrelecteur-modele: fil-b\nrevue: presente\n",
        retard=0,
        verdict=VerdictGitCi(VERDICT_GIT, _TETE, "success"),
    )


class TestEligibiliteCompacte(unittest.TestCase):
    def test_nominal_a3(self) -> None:
        resultat = juger(_dossier())
        self.assertEqual(resultat, Eligibilite(True, "", _TETE, False))
        self.assertEqual(rendre(resultat), f"{CONTEXTE} success {_TETE[:7]} {_TETE}\n")
        self.assertIs(resultat.fusionne, False)

    def test_meta_puis_arret(self) -> None:
        dossier = _dossier("src/brain_core/eligibilite_gouvernance.py")
        self.assertEqual(juger(dossier).motif, "meta_gouvernance")
        sale = dataclasses.replace(dossier, palier="A0", retard=3)
        self.assertEqual(juger(sale).motif, "meta_gouvernance")

    def test_forme_et_rendu(self) -> None:
        self.assertEqual(juger(None).motif, "illisible")
        self.assertEqual(rendre(Eligibilite(True, "", _TETE, True)), "refus illisible\n")
        self.assertTrue(DossierFusion.__dataclass_params__.frozen)
        self.assertIs(juger(_dossier()).fusionne, False)
