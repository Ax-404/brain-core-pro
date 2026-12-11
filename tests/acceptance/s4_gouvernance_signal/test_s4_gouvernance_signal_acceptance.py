"""Acceptation S4 : signal de gouvernance, écrite avant le code.

Contrat dans ``brain_core.gouvernance_signal``. Dossier neuf, jamais
retouché. Aucun ``tests/acceptance/`` déjà sur la base ne change.
Pas de schéma YAML, pas d'élargissement de ``docs/gouvernance.yml``,
pas de modification de ``eligibilite_gouvernance.py``. Le palier
effectif reste A0. ``fusionne`` reste faux. Aucune fusion n'est branchée.

``controler_chemins(chemins, liste=...) -> SignalGouvernance``.
``rendre(resultat) -> str``. ``ecrire_signal(resultat, cible=None)``
écrit le signal, et seulement le signal. ``SignalGouvernance`` est un
dataclass gelé : ``code``, ``signal``, ``refus_fusion``, ``motif``,
``palier``, ``eligibles``, ``fusionne``, ``chemins``. Aucun autre champ.
Deux appels donnent le même résultat. ``controler_chemins`` n'écrit
rien. Aucune exception sur les entrées de ces tests.

La liste est d'abord ``load_governance_paths()`` si elle est omise.
``None``, une valeur qui n'est pas un tuple, ou un tuple qui contient
autre chose qu'une chaîne : ``illisible``, ``code`` 1. Tuple vide :
``liste_vide``, ``code`` 1. Cet échec ne dépend pas des chemins, y
compris un chemin méta. Le signal n'est pas écrit. Le classement de
zones, lui, reste à 0.

Sinon chaque chemin est normalisé par le normaliseur du module
d'éligibilité. Un chemin refusé : ``illisible``, ``code`` 1. Un tuple
de chemins qui n'est pas un tuple : ``illisible``, ``code`` 1.

Méta : ``_meta_chemin`` ou ``_entrees_meta`` du module d'éligibilité,
ou le chemin ``.github/workflows`` et son préfixe. Refus de fusion
agent, signal ``revue d'Axel requise``, ``code`` 0, ``motif``
``refus fusion agent``, ``eligibles`` vide, chemins méta triés.
L'étape du job ``test`` (``scripts/ci/gouvernance_signal.py``) sort 0.

Autre chemin que ``path_is_governance`` reconnaît, sans être méta :
signal seul, ``code`` 0, ``refus_fusion`` faux, ``motif`` vide,
``eligibles`` ``("A2", "A3")``, pas de fusion. Ce n'est pas un refus
général, ni un second refus unique pour toute la liste.

Hors liste, ou aucun chemin : ``pas un refus de gouvernance``,
``code`` 0, signal vide. ``palier`` vaut ``A0`` dans tous les cas.
``rendre`` : le signal puis le refus puis les chemins, ou le signal
puis les chemins, ou le motif et un saut de ligne. Pas de réseau.
Le source du module ne contient ni ``subprocess``, ni ``socket``,
ni ``urllib``, ni ``httpx``, ni ``requests``, ni ``urlopen``,
ni ``write_text``, ni ``open(``, ni ``juger(``.
"""

from __future__ import annotations

import importlib.util
import io
import os
import subprocess  # nosec B404 # liste fixe
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

from brain_core.diff_control import REVIEW_MARK, Change, lock_report
from brain_core.diff_control import main as zones_main
from brain_core.eligibilite_gouvernance import _entrees_meta, _meta_chemin
from brain_core.gouvernance_liste import load_governance_paths, path_is_governance
from brain_core.gouvernance_signal import (
    SIGNAL,
    SignalGouvernance,
    controler_chemins,
    ecrire_signal,
    rendre,
)


ROOT = Path(__file__).resolve().parent
REPO = ROOT.parents[2]
MODULE = REPO / "src" / "brain_core" / "gouvernance_signal.py"
SCRIPT = REPO / "scripts" / "ci" / "gouvernance_signal.py"
_CHAMPS = {
    "code",
    "signal",
    "refus_fusion",
    "motif",
    "palier",
    "eligibles",
    "fusionne",
    "chemins",
}
_META = (
    "docs/gouvernance.yml",
    "src/brain_core/gouvernance.yml",
    "scripts/ci",
    "scripts/ci/note.py",
    ".github/workflows",
    ".github/workflows/ci.yml",
    "tests/acceptance/g1_fusion_gouvernance",
    "tests/acceptance/g1_fusion_gouvernance/essai.py",
    "CODEOWNERS",
    "src/brain_core/forge/github.py",
    "src/brain_core/eligibilite_gouvernance.py",
    "src/brain_core/autonomy/fusion_policy.py",
    "docs/faits-durables.md",
)
_AUTRES = (
    "docs/politique.md",
    "docs/plan-securite-machine.md",
    "docs/zones-diff.yml",
    "docs/glossaire.md",
    "pyproject.toml",
    ".github/ISSUE_TEMPLATE/bug.md",
    "src/brain_core/garde.py",
)
_HORS = (
    "README.md",
    "src/brain_core/lecture/reader.py",
    "tests/acceptance/s4_gouvernance_signal/test_s4_gouvernance_signal_acceptance.py",
)
_INTERDITS = (
    "subprocess",
    "socket",
    "urllib",
    "httpx",
    "requests",
    "urlopen",
    "write_text",
    "open(",
    "juger(",
)
_REFUS = "refus fusion agent"
_HORS_MOTIF = "pas un refus de gouvernance"


def _script():
    spec = importlib.util.spec_from_file_location("s4_gouvernance_signal_ci", SCRIPT)
    if spec is None or spec.loader is None:
        raise AssertionError(SCRIPT)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def _git(repo: Path, *args: str) -> None:
    subprocess.run(  # nosec B603, B607 # liste fixe
        ["git", "-C", repo.as_posix(), *args],
        check=True,
        capture_output=True,
    )


def _depot(chemin: str) -> tempfile.TemporaryDirectory[str]:
    temporaire = tempfile.TemporaryDirectory()
    repo = Path(temporaire.name)
    _git(repo, "init", "-q", "-b", "main")
    _git(repo, "config", "user.email", "bot@" + "example.invalid")
    _git(repo, "config", "user.name", "bot")
    (repo / "note.txt").write_text("base\n", encoding="utf-8")
    _git(repo, "add", "note.txt")
    _git(repo, "commit", "-q", "-m", "base")
    cible = repo / chemin
    cible.parent.mkdir(parents=True, exist_ok=True)
    cible.write_text("suite\n", encoding="utf-8")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "suite")
    return temporaire


class TestS4GouvernanceSignalAcceptance(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.script = _script()

    def test_forme(self) -> None:
        self.assertTrue(SignalGouvernance.__dataclass_params__.frozen)
        self.assertEqual(set(SignalGouvernance.__dataclass_fields__), _CHAMPS)
        self.assertEqual(SIGNAL, REVIEW_MARK)
        source = MODULE.read_text(encoding="utf-8")
        self.assertIn("_meta_chemin", source)
        self.assertIn("_entrees_meta", source)
        for mot in _INTERDITS:
            self.assertNotIn(mot, source)
        self.assertEqual(rendre(object()), "illisible\n")

    def test_liste_reelle_non_vide(self) -> None:
        liste = load_governance_paths()
        self.assertIs(type(liste), tuple)
        self.assertGreater(len(liste), 0)
        self.assertFalse(
            path_is_governance(
                "tests/acceptance/s4_gouvernance_signal/test_s4_gouvernance_signal_acceptance.py",
                liste,
            )
        )

    def test_meta_refus_signal_et_etape_a_zero(self) -> None:
        for chemin in _META:
            with self.subTest(chemin=chemin):
                if chemin.startswith(".github/workflows"):
                    self.assertIs(_meta_chemin(chemin), False)
                else:
                    self.assertIs(_meta_chemin(chemin), True)
                premier = controler_chemins((chemin,))
                second = controler_chemins((chemin,))
                self.assertEqual(premier, second)
                self._meta(premier, (chemin,))
                self._silence(chemin)
        groupe = controler_chemins(("CODEOWNERS", "docs/gouvernance.yml", "README.md"))
        self._meta(groupe, ("CODEOWNERS", "docs/gouvernance.yml"))
        self.assertNotIn("README.md", groupe.chemins)

    def test_entree_meta_couvre_un_descendant(self) -> None:
        liste = ("foo/gouvernance.yml/",)
        chemin = "foo/gouvernance.yml/bar.txt"
        self.assertIs(_meta_chemin(chemin), False)
        self.assertIs(_entrees_meta(liste, (chemin,)), True)
        self._meta(controler_chemins((chemin,), liste), (chemin,))

    def test_autre_chemin_signal_seul(self) -> None:
        for chemin in _AUTRES:
            with self.subTest(chemin=chemin):
                self.assertIs(_meta_chemin(chemin), False)
                self.assertIs(path_is_governance(chemin), True)
                resultat = controler_chemins((chemin,))
                self._signal_seul(resultat, (chemin,))
        groupe = controler_chemins(_AUTRES[:3])
        self._signal_seul(groupe, tuple(sorted(_AUTRES[:3])))
        self.assertNotEqual(groupe.motif, _REFUS)

    def test_hors_liste(self) -> None:
        for chemin in _HORS:
            with self.subTest(chemin=chemin):
                self.assertIs(_meta_chemin(chemin), False)
                self.assertIs(path_is_governance(chemin), False)
                self._hors(controler_chemins((chemin,)))
        self._hors(controler_chemins(()))
        normalise = controler_chemins(("./docs/politique.md", "docs\\politique.md"))
        self._signal_seul(normalise, ("docs/politique.md",))

    def test_liste_vide_ou_illisible(self) -> None:
        vide = controler_chemins(("docs/gouvernance.yml",), ())
        self._echec(vide, "liste_vide")
        self.assertEqual(controler_chemins(0, ()).motif, "liste_vide")
        for liste in (None, ["docs/politique.md"], ("docs/politique.md", 1), "docs/politique.md"):
            with self.subTest(liste=type(liste).__name__):
                self._echec(controler_chemins(("docs/gouvernance.yml",), liste), "illisible")
        self._echec(controler_chemins(("../secret",), ("docs/politique.md",)), "illisible")
        self._echec(controler_chemins("docs/politique.md"), "illisible")

    def test_zones_restent_a_zero(self) -> None:
        for valeur in (None, ()):
            with self.subTest(valeur=valeur):
                self.assertEqual(self._zones(valeur), 0)
                motif = "illisible" if valeur is None else "liste_vide"
                self._echec(controler_chemins(("docs/politique.md",), valeur), motif)
        self.assertEqual(self._zones(load_governance_paths()), 0)

    def test_verrou_inchange(self) -> None:
        liste = load_governance_paths()
        rapport = lock_report(
            (
                Change(
                    "tests/acceptance/s1_fuites_infra/test_s1_fuites_infra_acceptance.py",
                    "modified",
                ),
            ),
            ("tests/acceptance/s1_fuites_infra/",),
            liste,
        )
        self.assertIsNotNone(rapport)
        self.assertIn(
            "tests/acceptance/s1_fuites_infra/test_s1_fuites_infra_acceptance.py",
            rapport.blocked,
        )

    def test_etape_du_job(self) -> None:
        cas = (
            ("docs/gouvernance.yml", 0, True),
            (".github/workflows/ci.yml", 0, True),
            ("docs/politique.md", 0, False),
            ("README.md", 0, False),
        )
        for chemin, code, refus in cas:
            with self.subTest(chemin=chemin):
                with _depot(chemin) as nom:
                    obtenu, texte = self._run(Path(nom))
                self.assertEqual(obtenu, code)
                if refus:
                    self.assertIn(REVIEW_MARK, texte)
                    self.assertIn(_REFUS, texte)
                elif chemin == "README.md":
                    self.assertEqual(texte, _HORS_MOTIF + "\n")
                    self.assertNotIn(REVIEW_MARK, texte)
                else:
                    self.assertIn(REVIEW_MARK, texte)
                    self.assertNotIn(_REFUS, texte)
        with _depot("docs/politique.md") as nom:
            with patch("brain_core.gouvernance_liste.load_governance_paths", return_value=()):
                code, texte = self._run(Path(nom))
            self.assertEqual(code, 1)
            self.assertEqual(texte, "liste_vide\n")
            with patch("brain_core.gouvernance_liste.load_governance_paths", return_value=None):
                code, texte = self._run(Path(nom))
            self.assertEqual(code, 1)
            self.assertEqual(texte, "illisible\n")

    def test_signal_ecrit(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            meta = Path(tmp) / "meta.txt"
            autre = Path(tmp) / "autre.txt"
            hors = Path(tmp) / "hors.txt"
            ecrire_signal(controler_chemins(("docs/gouvernance.yml",)), meta.as_posix())
            ecrire_signal(controler_chemins(("docs/politique.md",)), autre.as_posix())
            ecrire_signal(controler_chemins(("README.md",)), hors.as_posix())
            ecrire_signal(controler_chemins(("docs/politique.md",), ()), Path(tmp).joinpath("vide.txt").as_posix())
            meta_texte = meta.read_text(encoding="utf-8")
            autre_texte = autre.read_text(encoding="utf-8")
            self.assertIn(REVIEW_MARK, meta_texte)
            self.assertIn(_REFUS, meta_texte)
            self.assertIn(REVIEW_MARK, autre_texte)
            self.assertNotIn(_REFUS, autre_texte)
            self.assertFalse(hors.exists())
            self.assertFalse(Path(tmp).joinpath("vide.txt").exists())

    def _meta(self, resultat: SignalGouvernance, chemins: tuple[str, ...]) -> None:
        self.assertEqual(resultat.code, 0)
        self.assertEqual(resultat.signal, REVIEW_MARK)
        self.assertIs(resultat.refus_fusion, True)
        self.assertEqual(resultat.motif, _REFUS)
        self.assertEqual(resultat.palier, "A0")
        self.assertEqual(resultat.eligibles, ())
        self.assertIs(resultat.fusionne, False)
        self.assertEqual(resultat.chemins, chemins)
        lignes = [REVIEW_MARK, _REFUS, *("  " + chemin for chemin in chemins)]
        self.assertEqual(rendre(resultat), "\n".join(lignes) + "\n")

    def _signal_seul(self, resultat: SignalGouvernance, chemins: tuple[str, ...]) -> None:
        self.assertEqual(resultat.code, 0)
        self.assertEqual(resultat.signal, REVIEW_MARK)
        self.assertIs(resultat.refus_fusion, False)
        self.assertEqual(resultat.motif, "")
        self.assertEqual(resultat.palier, "A0")
        self.assertEqual(resultat.eligibles, ("A2", "A3"))
        self.assertIs(resultat.fusionne, False)
        self.assertEqual(resultat.chemins, chemins)
        lignes = [REVIEW_MARK, *("  " + chemin for chemin in chemins)]
        self.assertEqual(rendre(resultat), "\n".join(lignes) + "\n")
        self.assertNotIn(_REFUS, rendre(resultat))

    def _hors(self, resultat: SignalGouvernance) -> None:
        self.assertEqual(resultat.code, 0)
        self.assertEqual(resultat.signal, "")
        self.assertIs(resultat.refus_fusion, False)
        self.assertEqual(resultat.motif, _HORS_MOTIF)
        self.assertEqual(resultat.palier, "A0")
        self.assertEqual(resultat.eligibles, ())
        self.assertIs(resultat.fusionne, False)
        self.assertEqual(resultat.chemins, ())
        self.assertEqual(rendre(resultat), _HORS_MOTIF + "\n")

    def _echec(self, resultat: SignalGouvernance, motif: str) -> None:
        self.assertEqual(resultat.code, 1)
        self.assertEqual(resultat.signal, "")
        self.assertIs(resultat.refus_fusion, False)
        self.assertEqual(resultat.motif, motif)
        self.assertEqual(resultat.palier, "A0")
        self.assertEqual(resultat.eligibles, ())
        self.assertIs(resultat.fusionne, False)
        self.assertEqual(resultat.chemins, ())
        self.assertEqual(rendre(resultat), motif + "\n")
        self.assertNotIn(REVIEW_MARK, rendre(resultat))

    def _silence(self, chemin: str) -> None:
        buf = io.StringIO()
        err = io.StringIO()
        with redirect_stdout(buf), redirect_stderr(err):
            controler_chemins((chemin,))
        self.assertEqual(buf.getvalue(), "")
        self.assertEqual(err.getvalue(), "")

    def _zones(self, valeur: object) -> int:
        previous = os.environ.pop("DIFF_CONTROL_BASE", None)
        buf = io.StringIO()
        try:
            with patch("brain_core.diff_control.load_governance_paths", return_value=valeur):
                with redirect_stdout(buf):
                    return zones_main(["zones"], root=REPO)
        finally:
            if previous is not None:
                os.environ["DIFF_CONTROL_BASE"] = previous

    def _run(self, repo: Path, args: list[str] | None = None) -> tuple[int, str]:
        previous = os.environ.pop("DIFF_CONTROL_BASE", None)
        summary = os.environ.pop("GITHUB_STEP_SUMMARY", None)
        buf = io.StringIO()
        try:
            with redirect_stdout(buf):
                code = self.script.main(args or [], root=repo)
        finally:
            if previous is not None:
                os.environ["DIFF_CONTROL_BASE"] = previous
            if summary is not None:
                os.environ["GITHUB_STEP_SUMMARY"] = summary
        return code, buf.getvalue()
