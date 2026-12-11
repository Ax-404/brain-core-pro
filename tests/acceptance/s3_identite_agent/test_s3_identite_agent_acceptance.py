"""Acceptation S3 : identité auteur et committer du lot.

Contrat à réaliser dans ``brain_core.identite_agent``. Le login du lot
est ``brain-pro-dev-bot[bot]``, le même littéral que ``SERVICE_ACTOR``
dans ``src/brain_core/identities.py``.

``parser_identite(texte) -> Identite | None``. ``Identite`` est un
dataclass gelé : ``nom``, ``courriel``. Aucun autre champ. La forme
acceptée est exactement ``nom <courriel>`` : un seul espace avant
``<``, nom sans ``<`` ni ``>``, courriel sans espace ni ``<`` ni ``>``.
Tout le reste, y compris une valeur qui n'est pas une chaîne, rend
``None``. Aucune exception.

``controler_plage(texte) -> ControleIdentite``. ``ControleIdentite``
est un dataclass gelé : ``accepte``, ``motif``. Aucun autre champ.
Une ligne est ``identite_auteur`` puis le séparateur U+001F puis
``identite_committer``. Les lignes sont lues dans l'ordre. Le premier
motif non vide gagne. Deux appels donnent le même résultat. Aucune
exception.

Motifs : ``illisible`` si le texte n'est pas une chaîne, est vide,
n'a aucune ligne, ou si une ligne ne se parse pas ; ``ecart`` si
l'auteur et le committer parsés diffèrent (nom ou courriel) ;
``login`` si les deux identités sont égales et que le nom n'est pas
le login, ou si le littéral du module diffère de ``SERVICE_ACTOR``.
``accepte`` est vrai seulement sans motif. ``motif`` vaut alors ``""``.

``rendre`` produit ``motif`` et un saut de ligne, ou ``""``. La sortie
ne contient ni nom ni courriel. Pas d'écriture. Pas de réseau. Pas de
sous-processus dans le module. Le source du module ne contient ni
``subprocess``, ni ``socket``, ni ``urllib``, ni ``httpx``, ni
``requests``, ni ``urlopen``, ni ``write_text``, ni ``write_bytes``,
ni ``open(``.

L'arbre suivi ne contient pas la forme numérique d'adresse noreply
de cette application : des chiffres, un ``+``, le login, puis le
domaine noreply. Les autres nombres des fiches ne comptent pas.
"""

from __future__ import annotations

import re
import subprocess  # nosec B404 # liste fixe
import unittest
from pathlib import Path

from brain_core.identite_agent import (
    ControleIdentite,
    Identite,
    controler_plage,
    parser_identite,
    rendre,
)
from brain_core.identities import SERVICE_ACTOR


ROOT = Path(__file__).resolve().parent
REPO = ROOT.parents[2]
MODULE = REPO / "src" / "brain_core" / "identite_agent.py"
IDENTITIES = REPO / "src" / "brain_core" / "identities.py"
LOGIN = "brain-pro-dev-bot[bot]"
_SEP = "\x1f"
_INTERDITS = (
    "subprocess",
    "socket",
    "urllib",
    "httpx",
    "requests",
    "urlopen",
    "write_text",
    "write_bytes",
    "open(",
)


def _courriel(local: str = "bot") -> str:
    return local + "@" + "example.invalid"


def _ligne(auteur: str, committer: str, courriel: str | None = None, autre: str | None = None) -> str:
    gauche = courriel if courriel is not None else _courriel()
    droite = autre if autre is not None else gauche
    return f"{auteur} <{gauche}>{_SEP}{committer} <{droite}>"


def _forme_numerique() -> re.Pattern[str]:
    domaine = "users" + "." + "noreply" + "." + "github" + "." + "com"
    return re.compile(r"\d+\+" + re.escape(LOGIN) + "@" + re.escape(domaine))


class TestS3IdentiteAgentAcceptance(unittest.TestCase):
    def test_champs(self) -> None:
        for classe, champs in (
            (Identite, {"nom", "courriel"}),
            (ControleIdentite, {"accepte", "motif"}),
        ):
            self.assertTrue(classe.__dataclass_params__.frozen)
            self.assertEqual(set(classe.__dataclass_fields__), champs)

    def test_parser_nominal(self) -> None:
        lu = parser_identite(LOGIN + " <" + _courriel() + ">")
        self.assertEqual(lu, Identite(LOGIN, _courriel()))

    def test_parser_refus(self) -> None:
        cas = (
            "",
            LOGIN,
            LOGIN + " <>",
            LOGIN + " <" + _courriel() + "> suite",
            "<" + _courriel() + ">",
            LOGIN + " <mauvais courriel>",
            "nom <a<b>",
            0,
        )
        for brut in cas:
            with self.subTest(brut=type(brut).__name__):
                self.assertIsNone(parser_identite(brut))

    def test_lot_nominal(self) -> None:
        texte = _ligne(LOGIN, LOGIN) + "\n" + _ligne(LOGIN, LOGIN) + "\n"
        premier = controler_plage(texte)
        second = controler_plage(texte)
        self.assertEqual(premier, second)
        self.assertIs(premier.accepte, True)
        self.assertEqual(premier.motif, "")
        self.assertEqual(rendre(premier), "")

    def test_ecart(self) -> None:
        cas = (
            _ligne(LOGIN, "autre"),
            _ligne("autre", "encore"),
            _ligne(LOGIN, LOGIN, autre=_courriel("autre")),
        )
        for texte in cas:
            with self.subTest(texte=texte):
                result = controler_plage(texte)
                self.assertIs(result.accepte, False)
                self.assertEqual(result.motif, "ecart")
                self.assertEqual(rendre(result), "ecart\n")
                self.assertNotIn("autre", rendre(result))
                self.assertNotIn(_courriel(), rendre(result))

    def test_login(self) -> None:
        cas = (
            _ligne("cursor-agent", "cursor-agent"),
            _ligne(LOGIN.upper(), LOGIN.upper()),
            _ligne(LOGIN + " ", LOGIN + " "),
        )
        for texte in cas:
            with self.subTest(texte=texte):
                result = controler_plage(texte)
                self.assertEqual(result.motif, "login")
                self.assertIs(result.accepte, False)
                self.assertEqual(rendre(result), "login\n")

    def test_premier_motif(self) -> None:
        texte = _ligne("cursor-agent", "cursor-agent") + "\n" + _ligne(LOGIN, "autre")
        self.assertEqual(controler_plage(texte).motif, "login")
        inverse = _ligne(LOGIN, "autre") + "\n" + _ligne("cursor-agent", "cursor-agent")
        self.assertEqual(controler_plage(inverse).motif, "ecart")

    def test_illisible(self) -> None:
        cas = ("", "\n", "sans separateur", _ligne(LOGIN, LOGIN) + _SEP + "encore", 0)
        for brut in cas:
            with self.subTest(brut=type(brut).__name__):
                result = controler_plage(brut)
                self.assertEqual(result.motif, "illisible")
                self.assertIs(result.accepte, False)
                self.assertEqual(rendre(result), "illisible\n")

    def test_login_dans_le_module_et_les_identites(self) -> None:
        self.assertEqual(SERVICE_ACTOR, LOGIN)
        module = MODULE.read_text(encoding="utf-8")
        self.assertIn(LOGIN, module)
        self.assertIn(LOGIN, IDENTITIES.read_text(encoding="utf-8"))
        for mot in _INTERDITS:
            self.assertNotIn(mot, module)

    def test_arbre_suivi_sans_forme_numerique(self) -> None:
        motif = _forme_numerique()
        liste = subprocess.check_output(  # nosec B603, B607 # liste fixe
            ["git", "ls-files", "-z"],
            cwd=REPO,
        )
        for rel in liste.split(b"\0"):
            if not rel:
                continue
            path = REPO / rel.decode("utf-8")
            if not path.is_file():
                continue
            try:
                texte = path.read_text(encoding="utf-8")
            except UnicodeDecodeError:
                continue
            self.assertIsNone(motif.search(texte), msg=rel.decode("utf-8"))
