"""Acceptation S6 : revue L3 liée au SHA de tête, écrite avant le code.

Contrat dans ``brain_core.revue_croisee``. Ne pas modifier
``tests/acceptance/l3-revue-croisee/``. L'oracle n'appelle ni modèle, ni
forge, ni git, ni le réseau. L'appelant fournit le corps, la tête, la
preuve et les commits connus.

``controler_lot(tete, demande, preuve, connus, event="", action="")``.
``rejouer_lot(declare, tete, demande, connus, event="", action="")``.
``rendre_lot(resultat)``. ``ControleLot`` : ``accepte``, ``motif``,
``sha``, ``auteur``, ``relecteur``. Dataclass gelé, sans contrôle dans
``__post_init__``. Un objet incohérent se construit ; ``rendre_lot``
écrit ``l3: refus (illisible)``.

``event`` est comparé après ``casefold``. ``pull_request`` est le seul
canal qui lie le SHA. ``action`` (``edited`` compris) ne change pas le
motif : le corps utilisé est l'argument ``demande``. Aucune exception.

Hors ``pull_request``, corps vide ou blanc : ``accepte`` vrai, motif
``quiet``, trois chaînes vides. La tête et la preuve ne sont pas lues.
``edited`` seul n'est pas ce canal. Un corps non vide hors canal est
évalué sans SHA : succès avec ``sha`` ``""``.

Sur ``pull_request``, la phase SHA est exactement ``controler_tete`` ou
``rejouer_lot`` via ``rejouer_tete`` (``brain_core.ci_tete``). Motif
copié, ``sha`` ``auteur`` ``relecteur`` vides. La déclaration ne
s'exécute que si cette phase accepte. Le lot vert exige les deux
fonctions. Court unique (7 à 39) et long (40) impriment le SHA de la
tête, pas la forme déclarée.

Clé : NFKC, ``strip``, ``casefold``, puis ``auteur-modele``,
``relecteur-modele`` ou ``revue``. U+2010 n'est pas un trait ASCII.
Valeur : NFKC puis ``strip``. La première occurrence est gardée, casse
comprise. Deux valeurs dont le ``casefold`` diffère : ``cle_divergente``,
modèles vides, avant tout autre motif de déclaration. Sinon, dans
l'ordre : ``champ_auteur_manquant``, ``champ_relecteur_manquant``,
``champ_falsifie``, ``revue_absente``. Deux modèles identiques avec
``revue: presente`` sont acceptés. Le jeton, après
NFKC, refuse ``://``, ``@``, ``/``, ``\\``, espace et tabulation.
``revue`` vaut ``presente`` après ``casefold``. ``evaluate`` et
``parse_declaration`` suivent ces clés. ``parse_declaration`` rend la
valeur retenue, y compris si les clés divergent.

Succès du lot : motif ``ok``, modèles non vides, ``sha`` égal à la tête
sur ``pull_request`` et ``""`` sinon. ``rendre_lot`` accepté avec SHA :
``l3: modeles distincts``, les deux modèles, puis ``<7> <40>``. Sans
SHA : les trois premières lignes. ``quiet`` : ``l3: rien a verifier``.
Refus cohérent : ``l3: refus (<motif>)``, sans SHA. Motifs de refus :
``illisible``, ``invente``, ``ambigu``, ``ancetre``, ``autre_branche``,
``manquant``, ``echec``, ``attente``, ``cle_divergente``,
``champ_auteur_manquant``, ``champ_relecteur_manquant``,
``champ_falsifie``, ``revue_absente``.

``main`` sans ``--tete`` et sans variable ``L3_REVUE_TETE`` garde
``evaluate`` puis ``render``. La variable présente, même vide, ou le
drapeau, bascule sur ``controler_lot``. ``--preuve`` ou
``L3_REVUE_PREUVE`` sinon la tête. Job ``test`` / ``completed`` /
``success``, sauf ``--job-nom``, ``--job-statut``, ``--job-conclusion``
et ``L3_REVUE_JOB_NOM``, ``L3_REVUE_JOB_STATUT``, ``L3_REVUE_JOB_CONCLUSION``.
``--connu`` (``SHA`` ou ``SHA:parent,parent``, répétable, forme
``--nom=valeur`` admise) remplace ``L3_REVUE_CONNUS`` (une ligne
``sha parents``). Sans graphe, un tête de 40 hex minuscules est un
commit sans parent ; sinon le graphe est vide. Les drapeaux gagnent
sur l'environnement. Sortie ``rendre_lot``, code 0 si ``accepte``.

Le workflow ``pull_request`` déclare les types ``opened``,
``synchronize``, ``reopened`` et ``edited``. Le pas qui lance
``scripts/ci/revue_croisee.py`` dans le job ``test`` passe le corps,
``github.event_name``, ``github.event.action`` et
``github.event.pull_request.head.sha``. Pas de ``continue-on-error``.
Le script reste un relais vers ``main`` : pas de sous-processus.

Imports autorisés dans le module : ``__future__``, ``dataclasses``,
``os``, ``sys``, ``unicodedata``, ``re``, ``typing``, ``collections``,
``brain_core``.
"""

from __future__ import annotations

import ast
import dataclasses
import inspect
import io
import os
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

import yaml

from brain_core.ci_tete import CommitConnu, JobCi, PreuveCi
from brain_core.revue_croisee import (
    OK_MARK,
    QUIET_MARK,
    ControleLot,
    controler_lot,
    evaluate,
    main,
    parse_declaration,
    rejouer_lot,
    rendre_lot,
)


ROOT = Path(__file__).resolve().parent
REPO = ROOT.parents[2]
MODULE = REPO / "src" / "brain_core" / "revue_croisee.py"
SCRIPT = REPO / "scripts" / "ci" / "revue_croisee.py"
WORKFLOW = REPO / ".github" / "workflows" / "ci.yml"
_AUTORISES = frozenset(
    {
        "__future__",
        "dataclasses",
        "os",
        "sys",
        "unicodedata",
        "re",
        "typing",
        "collections",
        "brain_core",
    }
)
_APPELS = frozenset({"urlopen", "system", "popen"})
_REFUS = "l3: refus (illisible)\n"
_ENV = (
    "L3_REVUE_DEMANDE",
    "L3_REVUE_EVENT",
    "L3_REVUE_ACTION",
    "L3_REVUE_TETE",
    "L3_REVUE_PREUVE",
    "L3_REVUE_CONNUS",
    "L3_REVUE_JOB_NOM",
    "L3_REVUE_JOB_STATUT",
    "L3_REVUE_JOB_CONCLUSION",
    "GITHUB_STEP_SUMMARY",
)


def _sha(char: str) -> str:
    return char * 40


HEAD = _sha("a")
PARENT = _sha("b")
GRAND = _sha("c")
OTHER = _sha("d")
CHILD = _sha("e")
MERGE = _sha("9")
INVENT = _sha("f")
CYCLE_A = _sha("8")
CYCLE_B = _sha("7")
AMBIG_A = "1111111a" + ("0" * 32)
AMBIG_B = "1111111b" + ("0" * 32)
CONNUS = (
    CommitConnu(HEAD, (PARENT,)),
    CommitConnu(PARENT, (GRAND,)),
    CommitConnu(GRAND, ()),
    CommitConnu(OTHER, ()),
    CommitConnu(CHILD, (HEAD,)),
    CommitConnu(MERGE, (PARENT, OTHER)),
    CommitConnu(AMBIG_A, ()),
    CommitConnu(AMBIG_B, ()),
)
_CORPS = "auteur-modele: composer\nrelecteur-modele: grok-4.7\nrevue: presente\n"
_LIENS = (
    ("parent", PARENT, "ancetre"),
    ("parent-court", PARENT[:7], "ancetre"),
    ("grand", GRAND, "ancetre"),
    ("autre", OTHER, "autre_branche"),
    ("descendant", CHILD, "autre_branche"),
    ("fusion", MERGE, "autre_branche"),
    ("ambigu", "1111111", "ambigu"),
    ("invente", INVENT, "invente"),
    ("court", HEAD[:6], "ambigu"),
    ("absent", "f" * 4, "invente"),
    ("casse", "A" * 7, "invente"),
    ("vide", "", "invente"),
    ("long", HEAD + "a", "invente"),
)
_TYPES = ("opened", "synchronize", "reopened", "edited")


def _plein(text: str) -> str:
    chars: list[str] = []
    for char in text:
        if "!" <= char <= "~":
            chars.append(chr(ord(char) + 0xFEE0))
        else:
            chars.append(char)
    return "".join(chars)


def _scheme() -> str:
    return "a" + chr(58) + chr(47) * 2 + "b"


def _ligne(cle: str, valeur: str) -> str:
    return f"{cle}: {valeur}\n"


def _job(
    nom: str = "test",
    statut: str = "completed",
    conclusion: str | None = "success",
) -> JobCi:
    return JobCi(nom=nom, statut=statut, conclusion=conclusion)


def _vert(sha: str) -> PreuveCi:
    return PreuveCi(sha=sha, jobs=(_job(),))


def _oui(
    auteur: str = "composer",
    relecteur: str = "grok-4.7",
    sha: str = HEAD,
) -> ControleLot:
    return ControleLot(True, "ok", sha, auteur, relecteur)


def _refus(motif: str) -> ControleLot:
    return ControleLot(False, motif, "", "", "")


def _rendu(auteur: str, relecteur: str, sha: str = "") -> str:
    text = f"{OK_MARK}\nauteur-modele: {auteur}\nrelecteur-modele: {relecteur}\n"
    if sha:
        return text + f"{sha[:7]} {sha}\n"
    return text


def _lot(
    preuve: PreuveCi,
    demande: str = _CORPS,
    event: str = "pull_request",
    action: str = "",
    tete: str = HEAD,
    connus: tuple[CommitConnu, ...] = CONNUS,
) -> ControleLot:
    return controler_lot(tete, demande, preuve, connus, event, action)


def _rejeu(
    declare: str,
    demande: str = _CORPS,
    event: str = "pull_request",
    action: str = "",
    tete: str = HEAD,
    connus: tuple[CommitConnu, ...] = CONNUS,
) -> ControleLot:
    return rejouer_lot(declare, tete, demande, connus, event, action)


def _connu(item: CommitConnu) -> str:
    if item.parents:
        return item.sha + ":" + ",".join(item.parents)
    return item.sha


def _run(argv: list[str], env: dict[str, str] | None = None) -> tuple[int, str, str]:
    saved = {key: os.environ.get(key) for key in _ENV}
    for key in _ENV:
        os.environ.pop(key, None)
    if env:
        os.environ.update(env)
    try:
        sortie, erreur = io.StringIO(), io.StringIO()
        with redirect_stdout(sortie), redirect_stderr(erreur):
            code = main(argv)
        return code, sortie.getvalue(), erreur.getvalue()
    finally:
        for key, value in saved.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value


class TestFormeS6(unittest.TestCase):
    def test_dossier_et_champs(self) -> None:
        self.assertEqual(ROOT.name, "s6_revue_l3_sha")
        self.assertNotIn("-", ROOT.name)
        self.assertEqual(ROOT.parent.name, "acceptance")
        self.assertEqual(QUIET_MARK, "l3: rien a verifier")
        self.assertEqual(OK_MARK, "l3: modeles distincts")
        self.assertEqual(
            [item.name for item in dataclasses.fields(ControleLot)],
            ["accepte", "motif", "sha", "auteur", "relecteur"],
        )
        self.assertTrue(dataclasses.is_dataclass(ControleLot))
        self.assertTrue(ControleLot.__dataclass_params__.frozen)
        self.assertIsNone(getattr(ControleLot, "__post_init__", None))

    def test_gel_et_signatures(self) -> None:
        lot = _oui()
        with self.assertRaises(dataclasses.FrozenInstanceError):
            setattr(lot, "sha", "x")
        self.assertEqual(
            list(inspect.signature(controler_lot).parameters),
            ["tete", "demande", "preuve", "connus", "event", "action"],
        )
        self.assertEqual(
            list(inspect.signature(rejouer_lot).parameters),
            ["declare", "tete", "demande", "connus", "event", "action"],
        )
        self.assertEqual(list(inspect.signature(rendre_lot).parameters), ["resultat"])
        self.assertEqual(inspect.signature(controler_lot).parameters["event"].default, "")
        self.assertEqual(inspect.signature(controler_lot).parameters["action"].default, "")
        self.assertEqual(rendre_lot(ControleLot(1, "ok", HEAD, "a", "b")), _REFUS)

    def test_module_sans_reseau(self) -> None:
        source = MODULE.read_text(encoding="utf-8")
        modules: set[str] = set()
        appels: set[str] = set()
        for node in ast.walk(ast.parse(source)):
            if isinstance(node, ast.Import):
                modules.update(alias.name.split(".")[0] for alias in node.names)
            elif isinstance(node, ast.ImportFrom):
                if node.level or node.module is None:
                    modules.add("relative")
                else:
                    modules.add(node.module.split(".")[0])
            elif isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
                appels.add(node.func.attr)
        self.assertLessEqual(modules, _AUTORISES)
        self.assertTrue(appels.isdisjoint(_APPELS))
        script = SCRIPT.read_text(encoding="utf-8")
        self.assertIn("from brain_core.revue_croisee import main", script)
        self.assertIn("SystemExit(main())", script)
        self.assertNotIn("subprocess", script)
        self.assertNotIn("urllib", script)


class TestClesS6(unittest.TestCase):
    def test_nfkc_et_premiere_valeur(self) -> None:
        corps = (
            _ligne(_plein("Auteur-Modele"), "\u3000Composer")
            + _ligne(_plein("auteur-modele"), "composer")
            + _ligne(_plein("relecteur-modele"), "grok-4.7")
            + _ligne(_plein("revue"), _plein("Presente"))
        )
        self.assertEqual(parse_declaration(corps)["auteur-modele"], "Composer")
        report = evaluate(corps, event="Pull_Request")
        self.assertTrue(report.ok)
        self.assertEqual(report.author_model, "Composer")
        self.assertEqual(report.reviewer_model, "grok-4.7")
        self.assertEqual(_lot(_vert(HEAD), corps, action="edited"), _oui("Composer"))
        self.assertEqual(_lot(_vert(HEAD), corps, action=None), _oui("Composer"))
        brut = "auteur-modele:composer\nrelecteur-modele:grok-4.7\nrevue:presente\n"
        self.assertTrue(evaluate(brut, event="pull_request").ok)

    def test_trait_non_ascii_et_scheme_pleine_largeur(self) -> None:
        trait = "auteur" + "\u2010" + "modele"
        corps = _ligne(trait, "composer") + _ligne("relecteur-modele", "grok") + _ligne("revue", "presente")
        self.assertEqual(evaluate(corps, event="pull_request").reason, "champ_auteur_manquant")
        faux = _ligne("auteur-modele", _plein(_scheme())) + _ligne("relecteur-modele", "grok")
        faux += _ligne("revue", "presente")
        report = evaluate(faux, event="pull_request")
        self.assertEqual(report.reason, "champ_falsifie")
        self.assertEqual(_lot(_vert(HEAD), faux), _refus("champ_falsifie"))

    def test_divergentes(self) -> None:
        cas = (
            _ligne("auteur-modele", "composer")
            + _ligne(_plein("AUTEUR-MODELE"), "grok")
            + _ligne("revue", "presente"),
            _ligne("auteur-modele", "composer")
            + _ligne("relecteur-modele", "grok")
            + _ligne("revue", "presente")
            + _ligne("revue", "absente"),
            _ligne("auteur-modele", "composer") + _ligne("auteur-modele", ""),
        )
        for corps in cas:
            with self.subTest(corps=corps.splitlines()[0]):
                report = evaluate(corps, event="pull_request")
                self.assertEqual(report.reason, "cle_divergente")
                self.assertEqual(report.author_model, "")
                self.assertEqual(report.reviewer_model, "")
                self.assertEqual(_lot(_vert(HEAD), corps), _refus("cle_divergente"))

    def test_ordre_declaration(self) -> None:
        cas = (
            (_ligne("relecteur-modele", "a b") + _ligne("revue", "presente"), "champ_auteur_manquant"),
            (_ligne("auteur-modele", "composer") + _ligne("revue", "presente"), "champ_relecteur_manquant"),
            (
                _ligne("auteur-modele", "a b") + _ligne("relecteur-modele", "a b") + _ligne("revue", "presente"),
                "champ_falsifie",
            ),
            (
                _ligne("auteur-modele", "composer") + _ligne("relecteur-modele", "Composer"),
                "revue_absente",
            ),
            (
                _ligne("auteur-modele", "composer") + _ligne("relecteur-modele", _plein("Composer")),
                "revue_absente",
            ),
            (
                _ligne("auteur-modele", "composer")
                + _ligne("relecteur-modele", "Composer")
                + _ligne("revue", "presente"),
                "ok",
            ),
            (
                _ligne("auteur-modele", "composer")
                + _ligne("relecteur-modele", "grok-4.7")
                + _ligne("revue", "absente"),
                "revue_absente",
            ),
            (_ligne("auteur-modele", "composer") + _ligne("relecteur-modele", "grok-4.7"), "revue_absente"),
        )
        for corps, motif in cas:
            with self.subTest(motif=motif):
                report = evaluate(corps, event="pull_request")
                self.assertEqual(report.reason, motif)
                if motif == "ok":
                    self.assertTrue(report.ok)
                    lot = _lot(_vert(HEAD), corps)
                    self.assertTrue(lot.accepte)
                    self.assertEqual(lot.motif, "ok")
                else:
                    self.assertEqual(_lot(_vert(HEAD), corps), _refus(motif))
        for valeur in ("a b", "a@b", "a/b", "a\\b", "ab" + "\u3000" + "cd", "a\tb"):
            with self.subTest(valeur=valeur):
                corps = _ligne("auteur-modele", valeur) + _ligne("relecteur-modele", "grok")
                corps += _ligne("revue", "presente")
                self.assertEqual(evaluate(corps, event="pull_request").reason, "champ_falsifie")


class TestLotS6(unittest.TestCase):
    def test_court_long_et_corps_a_jour(self) -> None:
        for declare in (HEAD, HEAD[:7], HEAD[:12], HEAD[:39]):
            with self.subTest(taille=len(declare)):
                got = _lot(_vert(declare))
                self.assertEqual(got, _oui())
                self.assertIs(type(got.accepte), bool)
                self.assertEqual(_rejeu(declare, action="edited"), _oui())
                self.assertEqual(rendre_lot(got), _rendu("composer", "grok-4.7", HEAD))
        suivi = _ligne("auteur-modele", "composer") + _ligne("relecteur-modele", "opus")
        suivi += _ligne("revue", "presente")
        edited = _lot(_vert(HEAD), suivi, action="edited")
        self.assertEqual(edited, _oui(relecteur="opus"))
        self.assertEqual(rendre_lot(edited), _rendu("composer", "opus", HEAD))
        self.assertEqual(_lot(_vert(HEAD), action="opened"), _lot(_vert(HEAD), action="closed"))

    def test_jobs_et_rejeu(self) -> None:
        jobs = (_job(), _job("lint", "completed", "failure"))
        self.assertEqual(_lot(PreuveCi(HEAD, jobs)), _oui())
        self.assertEqual(_lot(PreuveCi(HEAD, (_job(), _job()))), _oui())
        self.assertEqual(_rejeu(HEAD), _oui())
        self.assertEqual(_lot(PreuveCi(HEAD, (_job(conclusion="failure"),))), _refus("echec"))
        self.assertEqual(_lot(_vert(HEAD), connus=tuple(reversed(CONNUS))), _oui())

    def test_liens(self) -> None:
        for nom, declare, motif in _LIENS:
            with self.subTest(nom=nom):
                got = _lot(_vert(declare))
                self.assertEqual(got, _refus(motif))
                self.assertEqual(_rejeu(declare), _refus(motif))
                texte = rendre_lot(got)
                self.assertEqual(texte, f"l3: refus ({motif})\n")
                self.assertNotIn(HEAD, texte)

    def test_jobs_negatifs_et_priorite(self) -> None:
        cas = (
            ((), "manquant"),
            ((_job("lint"),), "manquant"),
            ((_job("Test"),), "manquant"),
            ((_job(conclusion="failure"),), "echec"),
            ((_job("test", "queued", "failure"),), "echec"),
            ((_job("test", "queued", None),), "attente"),
            ((_job(conclusion="Success"),), "attente"),
        )
        for jobs, motif in cas:
            with self.subTest(motif=motif, nom=jobs[0].nom if jobs else ""):
                self.assertEqual(_lot(PreuveCi(HEAD, jobs)), _refus(motif))
        melange = (_job(conclusion="failure"), _job("test", "queued", None))
        self.assertEqual(_lot(PreuveCi(HEAD, melange)), _refus("echec"))
        self.assertEqual(_lot(PreuveCi(PARENT, (_job(conclusion="failure"),))), _refus("ancetre"))
        same = _ligne("auteur-modele", "composer") + _ligne("relecteur-modele", "composer")
        same += _ligne("revue", "presente")
        self.assertEqual(_lot(PreuveCi(HEAD, (_job(conclusion="failure"),)), same), _refus("echec"))
        divergent = _ligne("auteur-modele", "composer") + _ligne("auteur-modele", "grok")
        self.assertEqual(_lot(_vert(PARENT), divergent), _refus("ancetre"))

    def test_hors_canal_et_forme(self) -> None:
        quiet = ControleLot(True, "quiet", "", "", "")
        self.assertEqual(evaluate("", event="push").reason, "quiet")
        self.assertEqual(evaluate(" \n\t", event="push").reason, "quiet")
        self.assertEqual(_lot(_vert(PARENT), "", "push"), quiet)
        self.assertEqual(_lot(_vert(PARENT), None, "push"), quiet)
        self.assertEqual(_lot(_vert(PARENT), "", "edited"), quiet)
        self.assertEqual(controler_lot(None, "", _vert(PARENT), CONNUS, "push", ""), quiet)
        self.assertEqual(_rejeu(PARENT, "", "push"), quiet)
        self.assertEqual(_lot(_vert(PARENT), _CORPS, "push"), _oui(sha=""))
        self.assertEqual(rendre_lot(_oui(sha="")), _rendu("composer", "grok-4.7"))
        self.assertEqual(_lot(_vert(HEAD), None), _refus("champ_auteur_manquant"))
        self.assertEqual(_lot(_vert(HEAD), " \n"), _refus("champ_auteur_manquant"))
        self.assertEqual(_lot(_vert(INVENT), tete=INVENT), _refus("invente"))
        cycle = CONNUS + (CommitConnu(CYCLE_A, (CYCLE_B,)), CommitConnu(CYCLE_B, (CYCLE_A,)))
        self.assertEqual(_lot(_vert(CYCLE_B), tete=CYCLE_A, connus=cycle), _refus("ancetre"))
        self.assertEqual(_lot(_vert(CYCLE_A), tete=CYCLE_A, connus=cycle), _oui(sha=CYCLE_A))
        formes = (
            _lot(_vert(HEAD), tete=HEAD[:39]),
            controler_lot(HEAD, _CORPS, _vert(HEAD), list(CONNUS), "pull_request", ""),
            controler_lot(None, _CORPS, _vert(HEAD), CONNUS, "pull_request", ""),
            _rejeu(None),
        )
        for got in formes:
            with self.subTest(got=got):
                self.assertEqual(got, _refus("illisible"))

    def test_rendu_et_silence(self) -> None:
        self.assertEqual(rendre_lot(_refus("ancetre")), "l3: refus (ancetre)\n")
        self.assertEqual(rendre_lot(ControleLot(True, "ok", HEAD[:7], "a", "b")), _REFUS)
        self.assertEqual(rendre_lot(ControleLot(True, "quiet", HEAD, "", "")), _REFUS)
        self.assertEqual(rendre_lot(ControleLot(False, "ancetre", HEAD, "", "")), _REFUS)
        self.assertEqual(rendre_lot(ControleLot(False, "nope", "", "", "")), _REFUS)
        self.assertEqual(rendre_lot(ControleLot(True, "ok", "", "", "")), _REFUS)
        self.assertEqual(rendre_lot(object()), _REFUS)
        self.assertEqual(rendre_lot(ControleLot(True, "quiet", "", "", "")), QUIET_MARK + "\n")
        sortie, erreur = io.StringIO(), io.StringIO()
        with patch("socket.socket", side_effect=RuntimeError("reseau")):
            with patch("subprocess.run", side_effect=RuntimeError("processus")):
                with redirect_stdout(sortie), redirect_stderr(erreur):
                    _lot(_vert(HEAD))
                    _rejeu(HEAD[:7])
                    evaluate(_CORPS, event="pull_request")
                    rendre_lot(_oui())
        self.assertEqual(sortie.getvalue(), "")
        self.assertEqual(erreur.getvalue(), "")


class TestMainS6(unittest.TestCase):
    def test_sans_tete_puis_avec_tete(self) -> None:
        code, sortie, erreur = _run(["--event", "pull_request", "--demande", _CORPS])
        self.assertEqual((code, erreur, sortie), (0, "", _rendu("composer", "grok-4.7")))
        code, sortie, erreur = _run(["--event=pull_request", "--demande", _CORPS, "--tete", HEAD])
        self.assertEqual((code, erreur), (0, ""))
        self.assertEqual(sortie, _rendu("composer", "grok-4.7", HEAD))
        divergent = _ligne("auteur-modele", "composer") + _ligne("auteur-modele", "grok")
        code, sortie, erreur = _run(["--event", "pull_request", "--demande", divergent])
        self.assertEqual(sortie, "l3: refus (cle_divergente)\n")
        self.assertEqual(code, 1)

    def test_preuve_environnement_et_calme(self) -> None:
        code, sortie, erreur = _run(
            ["--event", "pull_request", "--demande", _CORPS, "--tete", HEAD, "--preuve", PARENT]
        )
        self.assertEqual((code, sortie, erreur), (1, "l3: refus (invente)\n", ""))
        args = ["--event", "pull_request", "--demande", _CORPS, "--tete", HEAD, "--preuve", PARENT]
        for item in CONNUS:
            args.extend(["--connu", _connu(item)])
        code, sortie, _erreur = _run(args)
        self.assertEqual((code, sortie), (1, "l3: refus (ancetre)\n"))
        code, sortie, _erreur = _run(
            ["--event", "pull_request", "--demande", _CORPS, "--tete", HEAD, "--job-conclusion", "failure"]
        )
        self.assertEqual(sortie, "l3: refus (echec)\n")
        code, sortie, erreur = _run(["--event", "push", "--demande", "", "--tete", HEAD, "--preuve", PARENT])
        self.assertEqual((code, sortie, erreur), (0, QUIET_MARK + "\n", ""))
        self.assertNotIn(HEAD, sortie)
        code, sortie, _erreur = _run(["--event", "push", "--demande", _CORPS, "--tete", HEAD])
        self.assertEqual(sortie, _rendu("composer", "grok-4.7"))
        lignes = "\n".join(" ".join((item.sha, *item.parents)) for item in CONNUS)
        code, sortie, _erreur = _run(
            [],
            {
                "L3_REVUE_EVENT": "pull_request",
                "L3_REVUE_ACTION": "edited",
                "L3_REVUE_DEMANDE": _CORPS,
                "L3_REVUE_TETE": HEAD,
                "L3_REVUE_PREUVE": PARENT,
                "L3_REVUE_CONNUS": lignes,
            },
        )
        self.assertEqual(sortie, "l3: refus (ancetre)\n")
        code, sortie, _erreur = _run(
            ["--preuve", HEAD],
            {
                "L3_REVUE_EVENT": "pull_request",
                "L3_REVUE_DEMANDE": _CORPS,
                "L3_REVUE_TETE": HEAD,
                "L3_REVUE_PREUVE": PARENT,
            },
        )
        self.assertEqual(code, 0)
        self.assertIn(f"{HEAD[:7]} {HEAD}", sortie)


class TestFluxS6(unittest.TestCase):
    def test_edited_relance_la_tete(self) -> None:
        doc = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))
        raw = doc["on"] if "on" in doc else doc[True]
        self.assertIsInstance(raw, dict)
        pull = raw["pull_request"]
        self.assertIsInstance(pull, dict)
        for nom in _TYPES:
            self.assertIn(nom, pull["types"])
        self.assertIn("push", raw)
        step = None
        for item in doc["jobs"]["test"]["steps"]:
            if "revue_croisee.py" in str(item.get("run", "")):
                step = item
        self.assertIsNotNone(step)
        self.assertNotIn("continue-on-error", step)
        env = step["env"]
        self.assertIn("github.event.pull_request.body", env["L3_REVUE_DEMANDE"])
        self.assertIn("github.event_name", env["L3_REVUE_EVENT"])
        self.assertIn("github.event.action", env["L3_REVUE_ACTION"])
        self.assertIn("github.event.pull_request.head.sha", env["L3_REVUE_TETE"])
        self.assertNotIn("continue-on-error", WORKFLOW.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
