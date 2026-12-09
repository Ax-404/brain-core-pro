"""Acceptation J1c : quatre champs de fiche story, écrits avant le code.

Contrat à réaliser dans ``brain_core.harnais.brief``.

``controler_fiche(source) -> ControleFiche`` (``accepte``, ``motif``, ``champ``).

- ``str`` : corps déjà en mémoire. ``Path`` : fichier UTF-8.
- Chemin absent : ``fiche_absente``, ``champ`` vide, aucune exception.
- OSError autre ou UTF-8 invalide : ``fiche_illisible``, ``champ`` vide, aucune exception.
- Sept champs dans cet ordre, texte strip non vide :
  objectif, fini quand, jamais,
  critères d'acceptation, fichiers concernés, hors périmètre, tests attendus.
- Titres exacts, sans espace avant ni après :
  ``### OBJECTIF``, ``### FINI QUAND``, ``### JAMAIS``,
  ``### CRITÈRES D'ACCEPTATION``, ``### FICHIERS CONCERNÉS``,
  ``### HORS PÉRIMÈTRE``, ``### TESTS ATTENDUS``.
- Avant comparaison, chaque ligne : U+2018 et U+2019 deviennent ``'``,
  U+201C et U+201D deviennent ``"``. Si le texte après ``### `` est alors
  entouré d'une seule paire ``"`` ou ``'``, retirer cette paire une fois.
- Champ absent, vide ou fait d'espaces : ``accepte`` faux, motif
  ``brief_incomplet``, ``champ`` = le premier manquant dans l'ordre.
- Ordre des titres différent : même motif, ``champ`` = le premier titre
  canonique qui n'est pas à sa place.
- Passage : ``accepte`` vrai, ``motif`` et ``champ`` vides.
- ``read_brief`` reste le triplet (objectif, fini, jamais) ou ``None``.
  ``None`` si un des sept manque. Le garde refuse alors ``brief_incomplet``.
- Deux appels sur la même entrée donnent le même triplet.
"""

from __future__ import annotations

import hashlib
import unittest
from datetime import datetime, timezone
from pathlib import Path

from brain_core.contracts import MISSION_GO_LABEL
from brain_core.garde import GuardDecision, IssueView, MemoryGuard
from brain_core.harnais.brief import ControleFiche, agent_text, controler_fiche, read_brief


ROOT = Path(__file__).resolve().parent
FIXTURES = ROOT / "fixtures"
REPO = "example.invalid/org/projet"
WHEN = datetime(2026, 12, 9, 12, 0, tzinfo=timezone.utc)
TRIPLET = ("faire", "termine", "rien")
MOTIF = "brief_incomplet"
QUOTES = (0x2018, 0x2019, 0x201C, 0x201D)
MARKS = (
    "token",
    "dsn",
    "password",
    "ghp_",
    "http://",
    "https://",
)
CHAMPS = (
    ("champ_absent_criteres.md", "critères d'acceptation"),
    ("champ_absent_fichiers.md", "fichiers concernés"),
    ("champ_absent_hors.md", "hors périmètre"),
    ("champ_absent_tests.md", "tests attendus"),
    ("champ_vide_criteres.md", "critères d'acceptation"),
    ("champ_vide_fichiers.md", "fichiers concernés"),
    ("champ_vide_hors.md", "hors périmètre"),
    ("champ_vide_tests.md", "tests attendus"),
    ("champ_espaces_criteres.md", "critères d'acceptation"),
    ("champ_espaces_fichiers.md", "fichiers concernés"),
    ("champ_espaces_hors.md", "hors périmètre"),
    ("champ_espaces_tests.md", "tests attendus"),
)


def _texte(name: str) -> str:
    return (FIXTURES / name).read_text(encoding="utf-8")


def _triple(result: ControleFiche) -> tuple[bool, str, str]:
    return (result.accepte, result.motif, result.champ)


def _empreinte(result: ControleFiche) -> str:
    brut = f"{result.accepte}|{result.motif}|{result.champ}".encode()
    return hashlib.sha256(brut).hexdigest()


class TestJ1cFicheStoryAcceptance(unittest.TestCase):
    def test_nominal_quatre_champs(self) -> None:
        body = _texte("nominal.md")
        result = self._voir(body)
        self.assertIs(result.accepte, True)
        self.assertEqual(result.motif, "")
        self.assertEqual(result.champ, "")
        self.assertEqual(read_brief(body), TRIPLET)
        text = agent_text(body)
        self.assertIsNotNone(text)
        assert text is not None  # nosec B101 # assertion de test
        self.assertTrue(text.startswith("Oui chef\n"))
        decision = self._claim(body)
        self.assertEqual(decision.outcome, "launched")
        self.assertEqual(decision.reason, "premier")

    def test_rejeu_deterministe(self) -> None:
        body = _texte("nominal.md")
        chemin = FIXTURES / "nominal.md"
        premiers = (self._voir(body), self._voir(chemin))
        seconds = (self._voir(body), self._voir(chemin))
        attendu = (True, "", "")
        for result in (*premiers, *seconds):
            self.assertEqual(_triple(result), attendu)
        self.assertEqual(_empreinte(premiers[0]), _empreinte(seconds[0]))
        self.assertEqual(_empreinte(premiers[0]), _empreinte(premiers[1]))
        premier = self._claim(body).reason
        self.assertEqual(self._claim(body).reason, premier)
        self.assertEqual(premier, "premier")

    def test_champ_absent_vide_ou_espaces(self) -> None:
        for name, champ in CHAMPS:
            with self.subTest(name=name):
                self._incomplet(_texte(name), champ)

    def test_objectif_absent(self) -> None:
        self._incomplet(_texte("objectif_absent.md"), "objectif")

    def test_ordre_echange(self) -> None:
        self._incomplet(_texte("ordre_echange.md"), "fichiers concernés")

    def test_fiche_absente(self) -> None:
        chemin = FIXTURES / "absente.md"
        self.assertFalse(chemin.exists())
        result = self._voir(chemin)
        self.assertIs(result.accepte, False)
        self.assertEqual(result.motif, "fiche_absente")
        self.assertEqual(result.champ, "")
        encore = self._voir(chemin)
        self.assertEqual(_triple(result), _triple(encore))

    def test_fiche_illisible(self) -> None:
        binaire = FIXTURES / "fiche_illisible.bin"
        self.assertTrue(binaire.is_file())
        with self.assertRaises(UnicodeDecodeError):
            binaire.read_bytes().decode("utf-8")
        for source in (binaire, FIXTURES):
            with self.subTest(source=source.name):
                result = self._voir(source)
                self.assertIs(result.accepte, False)
                self.assertEqual(result.motif, "fiche_illisible")
                self.assertEqual(result.champ, "")
                self.assertEqual(_triple(result), _triple(self._voir(source)))

    def test_titres_typographiques(self) -> None:
        body = _texte("titres_typographiques.md")
        points = {ord(car) for car in body}
        for point in QUOTES:
            self.assertIn(point, points)
        result = self._voir(body)
        self.assertEqual(_triple(result), (True, "", ""))
        self.assertEqual(_triple(result), _triple(self._voir(body)))
        self.assertEqual(read_brief(body), TRIPLET)
        self.assertEqual(self._claim(body).reason, "premier")

    def test_titre_hors_normalisation(self) -> None:
        body = _texte("titre_hors_normalisation.md")
        self.assertIn("\u00ab", body)
        self.assertIn("\u00bb", body)
        for point in QUOTES:
            self.assertNotIn(chr(point), body)
        self._incomplet(body, "critères d'acceptation")

    def test_fixtures_sans_secret(self) -> None:
        for path in sorted(FIXTURES.glob("*.md")):
            text = path.read_text(encoding="utf-8").casefold()
            for mark in MARKS:
                self.assertNotIn(mark, text, msg=path.name)

    def _voir(self, source: str | Path) -> ControleFiche:
        result = controler_fiche(source)
        self.assertIsInstance(result, ControleFiche)
        return result

    def _incomplet(self, body: str, champ: str) -> None:
        result = self._voir(body)
        self.assertEqual(_triple(result), (False, MOTIF, champ))
        self.assertEqual(_triple(result), _triple(self._voir(body)))
        self.assertIsNone(read_brief(body))
        self.assertIsNone(agent_text(body))
        decision = self._claim(body)
        self.assertEqual(decision.outcome, "refused")
        self.assertEqual(decision.reason, MOTIF)

    def _claim(self, body: str) -> GuardDecision:
        return MemoryGuard().claim(
            repository=REPO,
            issue_number=7,
            view=IssueView(
                title="Titre",
                body=body,
                state="open",
                labels=(MISSION_GO_LABEL,),
            ),
            now=WHEN,
            attempt="j1c",
        )
