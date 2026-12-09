"""Acceptation D1 : preuve CI non fabriquée, liste de gouvernance complète.

Contrat à réaliser dans ``brain_core.revue_croisee``, ``scripts/ci/revue_croisee.py``,
``.github/workflows/ci.yml`` et ``docs/gouvernance.yml`` (copie empaquetée
``src/brain_core/gouvernance.yml`` identique). Ce dossier est le seul ajout.
L'oracle n'appelle ni la forge, ni un modèle, ni git, ni le réseau : l'appelant
fournit la tête, le graphe et l'état du check.

Canal CI : ``main([])`` avec ``L3_REVUE_TETE`` défini, sans ``--tete``.
Sans ``--preuve`` et sans ``L3_REVUE_PREUVE``, le triplet
``L3_REVUE_JOB_NOM``, ``L3_REVUE_JOB_STATUT``, ``L3_REVUE_JOB_CONCLUSION``
est lu tel quel. Une variable absente ne devient pas ``test``, ``completed``
ni ``success``. Sans ``--connu`` et sans ``L3_REVUE_CONNUS``, une tête de
40 hexadécimaux n'est pas un commit racine. Le code de sortie est celui de
``main`` ; le script CI ne fait que le relayer.

Le canal ``--tete`` et le canal qui fournit déjà ``--preuve`` ou
``L3_REVUE_PREUVE`` restent ceux de ``tests/acceptance/s6_revue_l3_sha/``.
Ce dossier ne les redéfinit pas.

Refus du canal CI, code différent de 0, marque de succès absente :
SHA ``a`` répété 40 fois ; SHA absent des commits connus ; check absent,
invalide ou non vert. Succès seulement si le SHA est dans le graphe et que
le job ``test`` est ``completed`` / ``success``.

Le pas ``scripts/ci/revue_croisee.py`` du job ``test`` transmet le triplet
par des expressions GitHub. Chaque expression contient ``${{``, désigne
``steps.``, ``github.``, ``needs.`` ou ``jobs.``, et porte ``nom`` ou
``name``, ``statut`` ou ``status``, ``conclusion``. Ce n'est pas le littéral
``test``, ``completed`` ou ``success``. Un ``steps.<id>`` pointe vers un pas
placé avant celui de la revue.

``path_is_governance`` est vrai pour chaque chemin omis : ``ci_tete.py``,
``fuites_infra.py`` (module et script), ``fusion_ci.py``, tout fichier sous
``src/brain_core/autonomy/``, ``anti_slop.py``, ``qualification.py``,
``gouvernance_liste.py``, ``CODEOWNERS``, ``docs/forge.md``,
``docs/deploiement.md``, ``forge/github.py``. La forme préfixe du dépôt est
un chemin qui se termine par ``/``. ``src/brain_core/commande.py``,
``src/brain_core/lecture/reader.py`` et ``README.md`` restent faux.
"""

from __future__ import annotations

import io
import os
import re
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

import yaml

from brain_core.gouvernance_liste import load_governance_paths, path_is_governance
from brain_core.revue_croisee import OK_MARK, main


ROOT = Path(__file__).resolve().parent
REPO = ROOT.parents[2]
MODULE = REPO / "src" / "brain_core" / "revue_croisee.py"
SCRIPT = REPO / "scripts" / "ci" / "revue_croisee.py"
WORKFLOW = REPO / ".github" / "workflows" / "ci.yml"
DOCS_LISTE = REPO / "docs" / "gouvernance.yml"
PAQUET_LISTE = REPO / "src" / "brain_core" / "gouvernance.yml"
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
_CORPS = "auteur-modele: composer\nrelecteur-modele: grok-4.7\nrevue: presente\n"
_INVENT = "a" * 40
_CONNU = "b" * 40
_INCONNU = "c" * 40
_PARENT = "d" * 40
_EXPR = re.compile(r"\$\{\{\s*(.*?)\s*\}\}")
_LITTERAL = re.compile(r"""^['\"]?(?:success|completed|test)['\"]?$""")
_STEP = re.compile(r"steps\.([A-Za-z0-9_-]+)\.outputs")
_JOBS = (
    ("L3_REVUE_JOB_NOM", ("nom", "name")),
    ("L3_REVUE_JOB_STATUT", ("statut", "status")),
    ("L3_REVUE_JOB_CONCLUSION", ("conclusion",)),
)
_NON_VERTS = (
    ("test", "completed", "failure"),
    ("test", "completed", "cancelled"),
    ("test", "completed", "timed_out"),
    ("test", "completed", ""),
    ("test", "completed", "Success"),
    ("test", "queued", "success"),
    ("test", "in_progress", ""),
    ("lint", "completed", "success"),
    ("", "completed", "success"),
)
_EXPLICITES = (
    "src/brain_core/ci_tete.py",
    "src/brain_core/fuites_infra.py",
    "scripts/ci/fuites_infra.py",
    "src/brain_core/fusion_ci.py",
    "src/brain_core/anti_slop.py",
    "src/brain_core/qualification.py",
    "src/brain_core/gouvernance_liste.py",
    "CODEOWNERS",
    "docs/forge.md",
    "docs/deploiement.md",
    "src/brain_core/forge/github.py",
)
_FORMES = (
    "./src/brain_core/ci_tete.py",
    "src/brain_core/./ci_tete.py",
    "src/brain_core/autonomy/../ci_tete.py",
    "src\\brain_core\\forge\\github.py",
)
_HORS = (
    "src/brain_core/commande.py",
    "src/brain_core/lecture/reader.py",
    "README.md",
)


def _sha_ligne(*items: str) -> str:
    return " ".join(items)


def _env(**extra: str) -> dict[str, str]:
    base = {
        "L3_REVUE_EVENT": "pull_request",
        "L3_REVUE_ACTION": "opened",
        "L3_REVUE_DEMANDE": _CORPS,
    }
    base.update(extra)
    return base


def _triplet(nom: str = "test", statut: str = "completed", conclusion: str = "success") -> dict[str, str]:
    return {
        "L3_REVUE_JOB_NOM": nom,
        "L3_REVUE_JOB_STATUT": statut,
        "L3_REVUE_JOB_CONCLUSION": conclusion,
    }


def _graphe(*lignes: str) -> str:
    return "\n".join(lignes) + "\n"


def _fichiers_autonomie() -> tuple[str, ...]:
    dossier = REPO / "src" / "brain_core" / "autonomy"
    return tuple(
        sorted(
            chemin.relative_to(REPO).as_posix()
            for chemin in dossier.rglob("*")
            if chemin.is_file()
        )
    )


def _run(env: dict[str, str]) -> tuple[int, str, str]:
    saved = {key: os.environ.get(key) for key in _ENV}
    for key in _ENV:
        os.environ.pop(key, None)
    os.environ.update(env)
    try:
        sortie, erreur = io.StringIO(), io.StringIO()
        with patch("socket.socket", side_effect=RuntimeError("reseau")):
            with patch("subprocess.run", side_effect=RuntimeError("processus")):
                with patch("urllib.request.urlopen", side_effect=RuntimeError("forge")):
                    with redirect_stdout(sortie), redirect_stderr(erreur):
                        code = main([])
        return code, sortie.getvalue(), erreur.getvalue()
    finally:
        for key, value in saved.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value


def _refus(env: dict[str, str]) -> tuple[int, str, str]:
    premier = _run(env)
    second = _run(env)
    if premier != second:
        raise AssertionError("rejeu instable")
    return premier


class TestPreuveCiD1(unittest.TestCase):
    def test_dossier(self) -> None:
        self.assertEqual(ROOT.name, "d1_durcissement_ci_gouvernance")
        self.assertEqual(ROOT.parent.name, "acceptance")
        self.assertTrue(SCRIPT.is_file())
        self.assertTrue(MODULE.is_file())

    def test_pas_de_preuve_synthetique(self) -> None:
        connus = _graphe(_sha_ligne(_CONNU, _PARENT), _PARENT)
        for action in ("opened", "synchronize", "reopened", "edited"):
            with self.subTest(action=action):
                code, sortie, erreur = _refus(
                    _env(L3_REVUE_ACTION=action, L3_REVUE_TETE=_CONNU, L3_REVUE_CONNUS=connus)
                )
                self.assertNotEqual(code, 0)
                self.assertNotIn(OK_MARK, sortie)
                self.assertNotIn(_CONNU, sortie)
                self.assertEqual(erreur, "")
        partiel = _env(
            L3_REVUE_TETE=_CONNU,
            L3_REVUE_CONNUS=connus,
            L3_REVUE_JOB_CONCLUSION="success",
        )
        code, sortie, erreur = _refus(partiel)
        self.assertNotEqual(code, 0)
        self.assertNotIn(OK_MARK, sortie)
        self.assertEqual(erreur, "")

    def test_sha_invente_quarante_a(self) -> None:
        cas = (
            _env(L3_REVUE_TETE=_INVENT),
            _env(L3_REVUE_TETE=_INVENT, **_triplet()),
            _env(
                L3_REVUE_TETE=_INVENT,
                L3_REVUE_CONNUS=_graphe(_CONNU),
                **_triplet(),
            ),
        )
        for env in cas:
            with self.subTest(connus="L3_REVUE_CONNUS" in env, job="L3_REVUE_JOB_NOM" in env):
                code, sortie, erreur = _refus(env)
                self.assertNotEqual(code, 0)
                self.assertNotIn(OK_MARK, sortie)
                self.assertNotIn(_INVENT, sortie)
                self.assertEqual(erreur, "")

    def test_sha_hors_commits_connus(self) -> None:
        env = _env(
            L3_REVUE_TETE=_INCONNU,
            L3_REVUE_CONNUS=_graphe(_sha_ligne(_CONNU, _PARENT), _PARENT),
            **_triplet(),
        )
        code, sortie, erreur = _refus(env)
        self.assertNotEqual(code, 0)
        self.assertNotIn(OK_MARK, sortie)
        self.assertNotIn(_INCONNU, sortie)
        self.assertEqual(erreur, "")

    def test_check_non_vert(self) -> None:
        connus = _graphe(_sha_ligne(_CONNU, _PARENT), _PARENT)
        for nom, statut, conclusion in _NON_VERTS:
            with self.subTest(nom=nom, statut=statut, conclusion=conclusion):
                env = _env(
                    L3_REVUE_TETE=_CONNU,
                    L3_REVUE_CONNUS=connus,
                    **_triplet(nom, statut, conclusion),
                )
                code, sortie, erreur = _refus(env)
                self.assertNotEqual(code, 0)
                self.assertNotIn(OK_MARK, sortie)
                self.assertEqual(erreur, "")

    def test_check_vert_sur_sha_connu(self) -> None:
        env = _env(
            L3_REVUE_TETE=_CONNU,
            L3_REVUE_CONNUS=_graphe(_sha_ligne(_CONNU, _PARENT), _PARENT),
            **_triplet(),
        )
        code, sortie, erreur = _refus(env)
        self.assertEqual(code, 0)
        self.assertEqual(erreur, "")
        self.assertIn(OK_MARK, sortie)
        self.assertIn(f"{_CONNU[:7]} {_CONNU}", sortie)
        self.assertNotIn(_INVENT, sortie)

    def test_script_relais_sans_forge(self) -> None:
        script = SCRIPT.read_text(encoding="utf-8")
        self.assertIn("from brain_core.revue_croisee import main", script)
        self.assertIn("SystemExit(main())", script)
        for mot in ("subprocess", "urllib", "socket", "requests", "success", "completed"):
            with self.subTest(mot=mot):
                self.assertNotIn(mot, script)

    def test_workflow_transmet_le_check(self) -> None:
        doc = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))
        etapes = doc["jobs"]["test"]["steps"]
        index = None
        for numero, etape in enumerate(etapes):
            if "revue_croisee.py" in str(etape.get("run", "")):
                index = numero
                break
        if not isinstance(index, int):
            self.fail("étape absente")
            return
        etape = etapes[index]
        self.assertNotIn("continue-on-error", etape)
        env = etape["env"]
        self.assertIn("github.event.pull_request.head.sha", env["L3_REVUE_TETE"])
        self.assertIn("github.event.pull_request.body", env["L3_REVUE_DEMANDE"])
        self.assertIn("github.event_name", env["L3_REVUE_EVENT"])
        self.assertIn("github.event.action", env["L3_REVUE_ACTION"])
        avant = {
            item.get("id")
            for item in etapes[:index]
            if isinstance(item, dict) and isinstance(item.get("id"), str)
        }
        for cle, marques in _JOBS:
            with self.subTest(cle=cle):
                self.assertIn(cle, env)
                valeur = env[cle]
                self.assertIsInstance(valeur, str)
                self.assertTrue(_expression_observee(valeur, marques), msg=valeur)
                for identifiant in _STEP.findall(valeur):
                    self.assertIn(identifiant, avant)


def _expression_observee(valeur: str, marques: tuple[str, ...]) -> bool:
    trouves = _EXPR.findall(valeur)
    if not trouves:
        return False
    if not any(token in valeur for token in ("steps.", "github.", "needs.", "jobs.")):
        return False
    if not any(marque in valeur for marque in marques):
        return False
    return all(item.strip() and _LITTERAL.fullmatch(item.strip()) is None for item in trouves)


class TestGouvernanceD1(unittest.TestCase):
    def test_path_is_governance_pour_chaque_chemin(self) -> None:
        autonomie = _fichiers_autonomie()
        self.assertIn("src/brain_core/autonomy/mission.py", autonomie)
        self.assertIn("src/brain_core/autonomy/fusion_policy.py", autonomie)
        self.assertGreaterEqual(len(autonomie), 10)
        chemins = _EXPLICITES + autonomie + _FORMES
        textes = {
            "docs": DOCS_LISTE.read_text(encoding="utf-8"),
            "paquet": PAQUET_LISTE.read_text(encoding="utf-8"),
        }
        listes = {nom: load_governance_paths(texte) for nom, texte in textes.items()}
        listes["actif"] = load_governance_paths()
        for nom, listed in listes.items():
            self.assertIsInstance(listed, tuple, msg=nom)
            for chemin in chemins:
                with self.subTest(source=nom, chemin=chemin):
                    self.assertTrue(path_is_governance(chemin, listed))
        for chemin in _HORS:
            with self.subTest(chemin=chemin):
                self.assertFalse(path_is_governance(chemin))
                self.assertTrue((REPO / chemin).is_file(), msg=chemin)


if __name__ == "__main__":
    unittest.main()
