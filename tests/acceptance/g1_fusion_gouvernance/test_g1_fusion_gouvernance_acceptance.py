"""Acceptation G1 : éligibilité de fusion gouvernance, écrite avant le code.

Contrat dans ``brain_core.eligibilite_gouvernance``. Dossier neuf,
jamais retouché. Aucun autre ``tests/acceptance/`` ne change. Pas de
workflow, ruleset, settings, ni fusion réelle. L'oracle n'appelle ni
forge, ni git, ni modèle, ni réseau. L'appelant fournit le dossier.

``juger(dossier) -> Eligibilite``. ``rendre(resultat) -> str``.
``DossierFusion``, ``VerdictGitCi`` et ``Eligibilite`` sont gelés, sans
``__post_init__``. Un objet incohérent se construit. ``juger`` et
``rendre`` ne lèvent pas sur les entrées de ces tests.

``DossierFusion`` : ``sur_main``, ``fiche``, ``chemins``, ``diff``,
``palier``, ``tete``, ``preuve``, ``connus``, ``demande``, ``retard``,
``verdict``. ``VerdictGitCi`` : ``contexte``, ``sha``, ``etat``.
``Eligibilite`` : ``accepte``, ``motif``, ``sha``, ``fusionne``.
``fusionne`` reste le booléen faux. ``CONTEXTE`` vaut
``brain-pro-ci/fusion-eligible`` : étiquette de l'oracle seulement.
``juger`` ne pose pas ce statut et ne fusionne pas. ``VERDICT_GIT`` vaut
``git-ci/verdict``.

Comparer les types avec ``type(x) is``, pas ``isinstance``. Forme
invalide : ``illisible``, ``sha`` vide. ``retard`` booléen est une forme
invalide. Le premier motif arrête : les fonctions des critères suivants
ne sont pas appelées.

1. ``sur_main`` faux, ou ``fiche`` vide ou blanche : ``fiche_non_approuvee``.
   Sinon une seule clôture dont la ligne, après ``strip``, est
   `` ```fichiers ``. La fermeture, après ``strip``, est `` ``` ``.
   Lignes intérieures vides ignorées. Chaque autre ligne est un chemin.
   Zéro chemin : ``liste_vide``. Clôture absente, multiple, non fermée,
   doublon, ou chemin refusé : ``fiche_illisible``.
2. ``chemins`` vide : ``diff_vide``. Sinon chaque chemin et chaque cible
   ``b/`` d'une ligne ``diff --git `` (deuxième mot, préfixe ``b/``) se
   normalise. Ensemble des cibles différent, ligne d'en-tête illisible,
   ou chemin refusé : ``diff_illisible``. Sinon un chemin hors de la liste
   de la fiche : ``diff_hors_liste``.
3. Pas de liste courte de chemins figée. Charger
   ``load_governance_paths`` sans argument. Le prédicat d'exclusion
   auto-merge (Axel seul) s'applique au chemin touché et à chaque entrée
   chargée. Une entrée préfixe qui l'admet couvre ses descendants.
   Le prédicat : dernier segment parmi ``faits-durables.md``,
   ``gouvernance.yml``, ``politique-autonomie.yml``, ``CODEOWNERS``,
   ``forge.md``, ``deploiement.md``, ``ci_tete.py``, ``fuites_infra.py``,
   ``fusion_ci.py``, ``revue_croisee.py``, ``diff_control.py``,
   ``anti_slop.py``, ``qualification.py``, ``gouvernance_liste.py``,
   ``eligibilite_gouvernance.py`` ; segment ``autonomy`` ; chemin
   ``scripts/ci`` ou préfixe ``scripts/ci/`` ; suffixe ``forge/github.py`` ;
   chemin ``tests/acceptance/g1_fusion_gouvernance`` ou son préfixe.
   Le module G1 est dans ce prédicat. Une fiche qui cite le chemin ne
   l'autorise pas : motif ``meta_gouvernance``, y compris si l'entrée
   manque encore au fichier. Ensuite, liste ``None`` : ``illisible``.
   Sinon au moins un chemin doit rendre vrai
   ``path_is_governance(chemin, liste)`` avec ce tuple. Sinon
   ``hors_gouvernance``. ``docs/politique.md``, ``src/brain_core/garde.py``
   et ``src/brain_core/forge/author.py`` sont de la gouvernance, pas
   l'exclusion.
4. ``palier`` est ``A2`` ou ``A3``. Sinon ``palier_refuse``.
5. ``brain_core.ci_tete.controler_tete(tete, preuve, connus)`` puis
   ``rejouer_tete(preuve.sha, tete, connus)``. Les deux doivent accepter,
   motif vide, ``sha`` égal à ``tete``. Sinon ``ci_`` plus le motif S5,
   ou ``ci_illisible`` si le motif n'est pas S5. Le job ``test`` de S5
   est la preuve vérification et secrets. Aucun booléen ne le remplace.
6. ``brain_core.revue_croisee.controler_lot`` puis ``rejouer_lot``, avec
   ``preuve.sha`` en tête déclarée du rejeu, ``event`` ``pull_request``
   et ``action`` ``opened``, en arguments positionnels. Succès : motif
   ``ok``, ``sha`` égal à ``tete``, modèles non vides et distincts après
   ``casefold``. C'est le PRÊT S6. ``quiet`` n'est pas un succès. Sinon
   ``revue_`` plus le motif S6, ou ``revue_illisible``.
7. ``retard`` entier différent de 0 : ``retard``.
8. ``brain_core.fuites_infra.controler_diff(diff)``. Succès seulement si
   ``accepte`` vrai, motif vide et ``marques`` vide. Sinon ``fuite_``
   plus le motif S1, ou ``fuite_illisible``.
9. ``verdict.contexte`` égal à ``git-ci/verdict``, ``sha`` égal à ``tete``,
   ``etat`` égal à ``success``. Sinon, dans l'ordre, ``verdict_absent``,
   ``verdict_autre_sha``, ``verdict_refuse``.

Les quatre appels S5/S6 et l'appel S1 se font par attribut au moment de
l'appel, dans cet ordre. Normalisation : barre oblique, ``strip``, refus
d'un absolu, d'un nul, de ``..`` et d'un segment hors
``^[A-Za-z0-9._+-]+$``. Les segments ``""`` et ``.`` disparaissent.
Accepté : motif vide, ``sha`` égal à ``tete``, ``fusionne`` faux.
``rendre`` accepté : ``brain-pro-ci/fusion-eligible success <7> <40>\\n``.
Refus cohérent, motif dans ``MOTIFS`` : ``refus <motif>\\n``, sans SHA.
Incohérent : ``refus illisible\\n``. Pas de sortie standard ni d'erreur.
Imports autorisés : ``__future__``, ``dataclasses``, ``re``, ``typing``,
``collections``, ``brain_core``. Pas d'``open``.
"""

from __future__ import annotations

import ast
import dataclasses
import io
import re
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

from brain_core import ci_tete, eligibilite_gouvernance, fuites_infra, gouvernance_liste, revue_croisee
from brain_core.ci_tete import CommitConnu, ControleTete, JobCi, PreuveCi
from brain_core.eligibilite_gouvernance import (
    CONTEXTE,
    VERDICT_GIT,
    DossierFusion,
    Eligibilite,
    VerdictGitCi,
    juger,
    rendre,
)
from brain_core.fuites_infra import ControleFuites, Marque, controler_diff
from brain_core.revue_croisee import ControleLot


DOSSIER = Path(__file__).resolve().parent
FIXTURES = DOSSIER / "fixtures"
MODULE = DOSSIER.parents[2] / "src" / "brain_core" / "eligibilite_gouvernance.py"
TETE = "a" * 40
PARENT = "b" * 40
COUSIN = "c" * 40
UN = "1" * 40
DEUX = "1" * 7 + "2" * 33
JOB = (JobCi("test", "completed", "success"),)
MOTIFS = (
    "illisible",
    "fiche_non_approuvee",
    "fiche_illisible",
    "liste_vide",
    "diff_vide",
    "diff_illisible",
    "diff_hors_liste",
    "meta_gouvernance",
    "hors_gouvernance",
    "palier_refuse",
    "ci_illisible",
    "ci_invente",
    "ci_ambigu",
    "ci_ancetre",
    "ci_autre_branche",
    "ci_manquant",
    "ci_echec",
    "ci_attente",
    "revue_illisible",
    "revue_invente",
    "revue_ambigu",
    "revue_ancetre",
    "revue_autre_branche",
    "revue_manquant",
    "revue_echec",
    "revue_attente",
    "revue_cle_divergente",
    "revue_champ_auteur_manquant",
    "revue_champ_relecteur_manquant",
    "revue_champ_falsifie",
    "revue_meme_modele",
    "revue_revue_absente",
    "revue_quiet",
    "retard",
    "fuite_illisible",
    "fuite_tailnet",
    "fuite_adresse",
    "fuite_hote",
    "fuite_machine",
    "verdict_absent",
    "verdict_autre_sha",
    "verdict_refuse",
)
META = (
    "docs/faits-durables.md",
    "docs/gouvernance.yml",
    "src/brain_core/gouvernance.yml",
    "autre/gouvernance.yml",
    "docs/politique-autonomie.yml",
    "src/brain_core/politique-autonomie.yml",
    "CODEOWNERS",
    "docs/CODEOWNERS",
    "docs/forge.md",
    "docs/deploiement.md",
    "scripts/ci/scan_secrets.py",
    "src/brain_core/ci_tete.py",
    "src/brain_core/fuites_infra.py",
    "src/brain_core/fusion_ci.py",
    "src/brain_core/revue_croisee.py",
    "src/brain_core/diff_control.py",
    "src/brain_core/anti_slop.py",
    "src/brain_core/qualification.py",
    "src/brain_core/gouvernance_liste.py",
    "src/brain_core/autonomy/fusion_policy.py",
    "src/brain_core/autonomy/__init__.py",
    "src/brain_core/forge/github.py",
    "src/brain_core/eligibilite_gouvernance.py",
    "tests/acceptance/g1_fusion_gouvernance/essai.py",
)
S5 = (
    "illisible",
    "invente",
    "ambigu",
    "ancetre",
    "autre_branche",
    "manquant",
    "echec",
    "attente",
)
S6 = (
    "invente",
    "cle_divergente",
    "champ_auteur_manquant",
    "champ_relecteur_manquant",
    "champ_falsifie",
    "meme_modele",
    "revue_absente",
)
S1 = ("tailnet", "adresse", "hote", "machine", "illisible")


def _fiche() -> str:
    return (FIXTURES / "fiche_main.md").read_text(encoding="utf-8")


def _diff() -> str:
    return (FIXTURES / "politique.diff").read_text(encoding="utf-8")


def _bloc(*chemins: str) -> str:
    return "```fichiers\n" + "\n".join(chemins) + "\n```\n"


def _diff_pour(chemin: str, ligne: str = "note locale") -> str:
    return (
        f"diff --git a/{chemin} b/{chemin}\n"
        f"--- a/{chemin}\n"
        f"+++ b/{chemin}\n"
        "@@ -1 +1,2 @@\n"
        " ligne\n"
        f"+{ligne}\n"
    )


def _demande(auteur: str, relecteur: str, revue: str = "presente") -> str:
    return f"auteur-modele: {auteur}\nrelecteur-modele: {relecteur}\nrevue: {revue}\n"


def _preuve(sha: str, jobs: tuple[JobCi, ...] = JOB) -> PreuveCi:
    return PreuveCi(sha, jobs)


def _base() -> DossierFusion:
    return DossierFusion(
        sur_main=True,
        fiche=_fiche(),
        chemins=("docs/politique.md",),
        diff=_diff(),
        palier="A2",
        tete=TETE,
        preuve=_preuve(TETE),
        connus=(CommitConnu(TETE, ()),),
        demande=_demande("fil-alpha", "fil-beta"),
        retard=0,
        verdict=VerdictGitCi(VERDICT_GIT, TETE, "success"),
    )


def _avec(chemin: str) -> DossierFusion:
    return dataclasses.replace(
        _base(),
        fiche=_bloc(chemin),
        chemins=(chemin,),
        diff=_diff_pour(chemin),
    )


class TestG1FusionGouvernance(unittest.TestCase):
    def test_nominal_a2(self) -> None:
        self._ok(_base())

    def test_nominal_a3_court_et_lint(self) -> None:
        lint = (JobCi("lint", "completed", "failure"), JobCi("test", "completed", "success"))
        self._ok(dataclasses.replace(_base(), palier="A3"))
        self._ok(dataclasses.replace(_base(), preuve=_preuve(TETE[:12])))
        self._ok(dataclasses.replace(_base(), preuve=_preuve(TETE, lint)))

    def test_diff_sous_ensemble_et_normalise(self) -> None:
        fiche = _bloc("docs/politique.md", "docs/grille-relecteur.md")
        self._ok(dataclasses.replace(_base(), fiche=fiche))
        self._ok(dataclasses.replace(_base(), chemins=("./docs/politique.md",)))
        self._ok(dataclasses.replace(_base(), chemins=("docs\\politique.md",)))
        fiche_vide = "```fichiers\n\ndocs/politique.md\n\n```\n"
        self._ok(dataclasses.replace(_base(), fiche=fiche_vide))
        self._ok(_avec("docs/rulesets/note.json"))
        self._ok(_avec("src/brain_core/garde.py"))
        self._ok(_avec("src/brain_core/forge/author.py"))

    def test_fiche_non_approuvee(self) -> None:
        self._refus(dataclasses.replace(_base(), sur_main=False), "fiche_non_approuvee")
        blanc = dataclasses.replace(_base(), sur_main=False, fiche="???", palier="A0")
        self._refus(blanc, "fiche_non_approuvee")
        self._refus(dataclasses.replace(_base(), fiche="  \n"), "fiche_non_approuvee")

    def test_fiche_illisible_ou_vide(self) -> None:
        cas = {
            "sans": "pas de liste\n",
            "double": _bloc("docs/politique.md") + _bloc("docs/politique.md"),
            "ouverte": "```fichiers\ndocs/politique.md\n",
            "doublon": _bloc("docs/politique.md", "docs/politique.md"),
            "parent": _bloc("../docs/politique.md"),
            "absolu": _bloc("/docs/politique.md"),
            "espace": _bloc("docs/politique.md autre"),
        }
        for nom, fiche in cas.items():
            with self.subTest(nom=nom):
                self._refus(dataclasses.replace(_base(), fiche=fiche), "fiche_illisible")
        self._refus(dataclasses.replace(_base(), fiche=_bloc()), "liste_vide")

    def test_diff_vide_illisible_hors_liste(self) -> None:
        self._refus(dataclasses.replace(_base(), chemins=()), "diff_vide")
        autre = dataclasses.replace(_base(), diff=_diff_pour("src/brain_core/garde.py"))
        self._refus(autre, "diff_illisible")
        chemins = ("docs/politique.md", "docs/autonomie.md")
        diff = _diff_pour("docs/politique.md") + _diff_pour("docs/autonomie.md")
        self._refus(dataclasses.replace(_base(), chemins=chemins, diff=diff), "diff_hors_liste")

    def test_meta_et_hors_gouvernance(self) -> None:
        for chemin in META:
            with self.subTest(chemin=chemin):
                self._refus(_avec(chemin), "meta_gouvernance")
        self._refus(_avec("src/brain_core/lecture/reader.py"), "hors_gouvernance")
        for second in ("docs/faits-durables.md", "CODEOWNERS", "src/brain_core/ci_tete.py"):
            with self.subTest(second=second):
                chemins = ("docs/politique.md", second)
                diff = _diff_pour(chemins[0]) + _diff_pour(second)
                dossier = dataclasses.replace(
                    _base(),
                    fiche=_bloc(*chemins),
                    chemins=chemins,
                    diff=diff,
                )
                self._refus(dossier, "meta_gouvernance")

    def test_liste_gouvernance(self) -> None:
        with patch.object(gouvernance_liste, "load_governance_paths", lambda *_a, **_k: None):
            self._refus(dataclasses.replace(_base(), palier="A0"), "illisible")
            self._refus(_avec("docs/gouvernance.yml"), "meta_gouvernance")
            self._refus(_avec("CODEOWNERS"), "meta_gouvernance")
            self._refus(_avec("src/brain_core/forge/github.py"), "meta_gouvernance")
        listed = ("docs/politique.md",)

        def charge(*_args: object, **_kwargs: object) -> tuple[str, ...]:
            return listed

        def touche(path: str, chemins: tuple[str, ...] | None = None) -> bool:
            if chemins != listed:
                return False
            return path == "docs/politique.md"

        with (
            patch.object(gouvernance_liste, "load_governance_paths", charge),
            patch.object(gouvernance_liste, "path_is_governance", touche),
        ):
            self._ok(_base())
            for chemin in ("CODEOWNERS", "docs/forge.md", "src/brain_core/anti_slop.py"):
                with self.subTest(chemin=chemin):
                    self._refus(_avec(chemin), "meta_gouvernance")

    def test_palier_et_retard(self) -> None:
        for palier in ("A0", "A1", "", "a2", "A2 ", "A4"):
            with self.subTest(palier=palier):
                self._refus(dataclasses.replace(_base(), palier=palier), "palier_refuse")
        for retard in (1, -1, 2):
            with self.subTest(retard=retard):
                self._refus(dataclasses.replace(_base(), retard=retard), "retard")

    def test_ci_reelle(self) -> None:
        cas = (
            (_preuve(TETE, ()), (CommitConnu(TETE, ()),), "ci_manquant"),
            (_preuve(TETE, (JobCi("test", "completed", "failure"),)), (CommitConnu(TETE, ()),), "ci_echec"),
            (_preuve(TETE, (JobCi("test", "queued", None),)), (CommitConnu(TETE, ()),), "ci_attente"),
            (_preuve(PARENT), (CommitConnu(TETE, (PARENT,)), CommitConnu(PARENT, ())), "ci_ancetre"),
            (_preuve(COUSIN), (CommitConnu(TETE, ()), CommitConnu(COUSIN, ())), "ci_autre_branche"),
            (_preuve("d" * 40), (CommitConnu(TETE, ()),), "ci_invente"),
            (_preuve(UN[:7]), (CommitConnu(UN, ()), CommitConnu(DEUX, ())), "ci_ambigu"),
        )
        for preuve, connus, motif in cas:
            with self.subTest(motif=motif):
                dossier = dataclasses.replace(_base(), tete=connus[0].sha, preuve=preuve, connus=connus)
                dossier = dataclasses.replace(dossier, verdict=VerdictGitCi(VERDICT_GIT, dossier.tete, "success"))
                self._refus(dossier, motif)

    def test_contrats_primes(self) -> None:
        for motif in S5:
            with self.subTest(contrat="s5", motif=motif):
                refus = ControleTete(False, motif, "")
                with patch.object(ci_tete, "controler_tete", lambda *_a, refus=refus, **_k: refus):
                    self._refus(_base(), "ci_" + motif)
        with patch.object(ci_tete, "controler_tete", lambda *_a, **_k: ControleTete(False, "bizarre", "")):
            self._refus(_base(), "ci_illisible")
        with patch.object(ci_tete, "rejouer_tete", lambda *_a, **_k: ControleTete(False, "ancetre", "")):
            self._refus(_base(), "ci_ancetre")
        for motif in S6:
            with self.subTest(contrat="s6", motif=motif):
                refus = ControleLot(False, motif, "", "", "")
                with patch.object(revue_croisee, "controler_lot", lambda *_a, refus=refus, **_k: refus):
                    self._refus(_base(), "revue_" + motif)
        calme = ControleLot(True, "quiet", "", "", "")
        with patch.object(revue_croisee, "controler_lot", lambda *_a, **_k: calme):
            self._refus(_base(), "revue_quiet")
        mauvais = ControleLot(True, "ok", PARENT, "fil-alpha", "fil-beta")
        with patch.object(revue_croisee, "controler_lot", lambda *_a, **_k: mauvais):
            self._refus(_base(), "revue_illisible")
        meme = ControleLot(False, "meme_modele", "", "", "")
        with patch.object(revue_croisee, "rejouer_lot", lambda *_a, **_k: meme):
            self._refus(_base(), "revue_meme_modele")
        for motif in S1:
            with self.subTest(contrat="s1", motif=motif):
                refus = ControleFuites(False, motif, ())
                with patch.object(fuites_infra, "controler_diff", lambda *_a, refus=refus, **_k: refus):
                    self._refus(_base(), "fuite_" + motif)
        sale = ControleFuites(True, "", (Marque("chemin", 1, "hote"),))
        with patch.object(fuites_infra, "controler_diff", lambda *_a, **_k: sale):
            self._refus(_base(), "fuite_illisible")

    def test_revue_et_fuite_reelles(self) -> None:
        cas = (
            (_demande("fil-alpha", "fil-alpha"), "revue_meme_modele"),
            (_demande("", "fil-beta"), "revue_champ_auteur_manquant"),
            (_demande("fil-alpha", "fil-beta", "absente"), "revue_revue_absente"),
            (_demande("fil/alpha", "fil-beta"), "revue_champ_falsifie"),
        )
        for demande, motif in cas:
            with self.subTest(motif=motif):
                self._refus(dataclasses.replace(_base(), demande=demande), motif)
        diverge = "auteur-modele: fil-alpha\nauteur-modele: fil-autre\n" + _demande("fil-alpha", "fil-beta")
        self._refus(dataclasses.replace(_base(), demande=diverge), "revue_cle_divergente")
        nom = "alpha" + "." + "dev"
        self.assertNotIn(nom, _diff())
        fuite = dataclasses.replace(_base(), diff=_diff_pour("docs/politique.md", "voir " + nom))
        result = juger(fuite)
        self.assertEqual(result.motif, "fuite_hote")
        self.assertNotIn(nom, rendre(result))
        self.assertNotIn(nom, repr(result))
        binaire = dataclasses.replace(_base(), diff=_diff() + "GIT binary patch\n")
        self._refus(binaire, "fuite_illisible")

    def test_verdict_et_premier_motif(self) -> None:
        base = _base()
        autre = VerdictGitCi("brain-pro-ci/verification", TETE, "success")
        self._refus(dataclasses.replace(base, verdict=autre), "verdict_absent")
        court = VerdictGitCi(VERDICT_GIT, TETE[:7], "success")
        self._refus(dataclasses.replace(base, verdict=court), "verdict_autre_sha")
        for etat in ("failure", "pending", "Success", "", "success "):
            with self.subTest(etat=etat):
                verdict = VerdictGitCi(VERDICT_GIT, TETE, etat)
                self._refus(dataclasses.replace(base, verdict=verdict), "verdict_refuse")
        self._refus(dataclasses.replace(base, sur_main=False, palier="A0", retard=2), "fiche_non_approuvee")
        self._refus(dataclasses.replace(_avec("docs/gouvernance.yml"), palier="A0"), "meta_gouvernance")
        self._refus(dataclasses.replace(base, palier="A0", retard=4), "palier_refuse")
        nom = "alpha" + "." + "dev"
        sale = dataclasses.replace(base, diff=_diff_pour("docs/politique.md", "voir " + nom))
        sale = dataclasses.replace(sale, verdict=VerdictGitCi(VERDICT_GIT, TETE, "failure"))
        self._refus(sale, "fuite_hote")

    def test_delegue_puis_coupe(self) -> None:
        vus: list[str] = []
        reel_tete = ci_tete.controler_tete
        reel_rejoue = ci_tete.rejouer_tete
        reel_lot = revue_croisee.controler_lot
        reel_relot = revue_croisee.rejouer_lot
        reel_fuite = fuites_infra.controler_diff

        def voir_tete(*args: object, **kwargs: object) -> ControleTete:
            vus.append("tete")
            return reel_tete(*args, **kwargs)

        def voir_rejoue(*args: object, **kwargs: object) -> ControleTete:
            vus.append("rejoue")
            self.assertEqual(args[0], TETE)
            return reel_rejoue(*args, **kwargs)

        def voir_lot(*args: object, **kwargs: object) -> ControleLot:
            vus.append("lot")
            self.assertEqual(args[4], "pull_request")
            self.assertEqual(args[5], "opened")
            return reel_lot(*args, **kwargs)

        def voir_relot(*args: object, **kwargs: object) -> ControleLot:
            vus.append("relot")
            self.assertEqual(args[4], "pull_request")
            self.assertEqual(args[5], "opened")
            return reel_relot(*args, **kwargs)

        def voir_fuite(*args: object, **kwargs: object) -> ControleFuites:
            vus.append("fuite")
            self.assertIs(type(args[0]), str)
            return reel_fuite(*args, **kwargs)

        with (
            patch.object(ci_tete, "controler_tete", voir_tete),
            patch.object(ci_tete, "rejouer_tete", voir_rejoue),
            patch.object(revue_croisee, "controler_lot", voir_lot),
            patch.object(revue_croisee, "rejouer_lot", voir_relot),
            patch.object(fuites_infra, "controler_diff", voir_fuite),
        ):
            self.assertIs(juger(_base()).accepte, True)
        self.assertEqual(vus, ["tete", "rejoue", "lot", "relot", "fuite"])

        def boom(*_args: object, **_kwargs: object) -> ControleTete:
            raise AssertionError("s5")

        with patch.object(ci_tete, "controler_tete", boom):
            self._refus(dataclasses.replace(_base(), sur_main=False), "fiche_non_approuvee")
        with patch.object(fuites_infra, "controler_diff", boom):
            self._refus(dataclasses.replace(_base(), retard=1), "retard")

    def test_forme_rendre_et_silence(self) -> None:
        base = _base()
        sous = type("SousDossier", (DossierFusion,), {})(
            base.sur_main,
            base.fiche,
            base.chemins,
            base.diff,
            base.palier,
            base.tete,
            base.preuve,
            base.connus,
            base.demande,
            base.retard,
            base.verdict,
        )
        objets = (
            None,
            base.fiche,
            dataclasses.replace(base, chemins=["docs/politique.md"]),
            dataclasses.replace(base, retard=True),
            dataclasses.replace(base, sur_main=1),
            dataclasses.replace(base, preuve=None),
            sous,
        )
        for objet in objets:
            with self.subTest(type=type(objet).__name__):
                result = juger(objet)
                self.assertIs(result.accepte, False)
                self.assertEqual(result.motif, "illisible")
                self.assertEqual(result.sha, "")
                self.assertIs(result.fusionne, False)
        for motif in MOTIFS:
            with self.subTest(motif=motif):
                self.assertEqual(rendre(Eligibilite(False, motif, "", False)), f"refus {motif}\n")
        self.assertEqual(rendre(Eligibilite(False, "libre", "", False)), "refus illisible\n")
        self.assertEqual(rendre(Eligibilite(True, "", TETE, True)), "refus illisible\n")
        self.assertEqual(rendre(Eligibilite(True, "", "court", False)), "refus illisible\n")
        self.assertEqual(rendre(None), "refus illisible\n")
        sortie, erreur = io.StringIO(), io.StringIO()
        with redirect_stdout(sortie), redirect_stderr(erreur):
            self._ok(base)
            self._refus(dataclasses.replace(base, sur_main=False), "fiche_non_approuvee")
        self.assertEqual(sortie.getvalue(), "")
        self.assertEqual(erreur.getvalue(), "")

    def test_module_et_fixtures(self) -> None:
        self.assertEqual(DOSSIER.name, "g1_fusion_gouvernance")
        self.assertEqual(DOSSIER.parent.name, "acceptance")
        self.assertEqual(CONTEXTE, "brain-pro-ci/fusion-eligible")
        self.assertEqual(VERDICT_GIT, "git-ci/verdict")
        self.assertTrue(DossierFusion.__dataclass_params__.frozen)
        self.assertTrue(Eligibilite.__dataclass_params__.frozen)
        self.assertTrue(VerdictGitCi.__dataclass_params__.frozen)
        self.assertEqual(
            tuple(item.name for item in dataclasses.fields(DossierFusion)),
            (
                "sur_main",
                "fiche",
                "chemins",
                "diff",
                "palier",
                "tete",
                "preuve",
                "connus",
                "demande",
                "retard",
                "verdict",
            ),
        )
        champs = tuple(item.name for item in dataclasses.fields(Eligibilite))
        self.assertEqual(champs, ("accepte", "motif", "sha", "fusionne"))
        self.assertEqual(tuple(item.name for item in dataclasses.fields(VerdictGitCi)), ("contexte", "sha", "etat"))
        self.assertTrue(
            set(vars(eligibilite_gouvernance)).isdisjoint(
                {"merge", "fusionner", "attempt_ci_merge", "poser_statut", "publier_statut"}
            )
        )
        self.assertEqual(_diff_pour("docs/politique.md"), _diff())
        self.assertTrue(controler_diff(_diff()).accepte)
        for path in FIXTURES.iterdir():
            texte = path.read_text(encoding="utf-8")
            self.assertNotIn("://", texte)
            self.assertNotIn("ghp_", texte)
            self.assertIsNone(re.search(r"(?<!@)@(?!@)", texte))
        source = MODULE.read_text(encoding="utf-8")
        modules: set[str] = set()
        for node in ast.walk(ast.parse(source)):
            if isinstance(node, ast.Import):
                modules.update(alias.name.split(".")[0] for alias in node.names)
            elif isinstance(node, ast.ImportFrom):
                if node.level or node.module is None:
                    modules.add("relative")
                else:
                    modules.add(node.module.split(".")[0])
            elif isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
                self.assertNotEqual(node.func.id, "open")
        self.assertLessEqual(
            modules,
            frozenset({"__future__", "dataclasses", "re", "typing", "collections", "brain_core"}),
        )

    def _ok(self, dossier: DossierFusion) -> None:
        result = juger(dossier)
        self.assertEqual(juger(dossier), result)
        self.assertIs(type(result), Eligibilite)
        self.assertIs(result.accepte, True)
        self.assertEqual(result.motif, "")
        self.assertEqual(result.sha, dossier.tete)
        self.assertIs(result.fusionne, False)
        court = dossier.tete[:7]
        self.assertEqual(rendre(result), f"brain-pro-ci/fusion-eligible success {court} {dossier.tete}\n")

    def _refus(self, dossier: DossierFusion, motif: str) -> None:
        result = juger(dossier)
        self.assertEqual(juger(dossier), result)
        self.assertIs(type(result), Eligibilite)
        self.assertIs(result.accepte, False)
        self.assertEqual(result.motif, motif)
        self.assertEqual(result.sha, "")
        self.assertIs(result.fusionne, False)
        self.assertEqual(rendre(result), f"refus {motif}\n")
        self.assertNotIn(dossier.tete, rendre(result))
