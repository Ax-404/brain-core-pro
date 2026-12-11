"""Acceptation S2 : pas de réseau ni de modèle sur le chemin CI.

Contrat à réaliser dans ``brain_core.pas_reseau_ci``. Pas de branchement
workflow dans ce lot. L'oracle n'ouvre aucun socket et n'importe aucun
SDK modèle.

``controler_chemin(source) -> ControleReseau`` (``accepte``, ``motif``,
``marques``). ``rendre(resultat) -> str``. ``activer_garde()`` est
idempotente et n'est jamais levée par une variable d'environnement.
``RefusReseau`` est une ``Exception`` dont ``motif`` vaut ``http`` ou
``modele``. ``Marque`` et ``ControleReseau`` sont des dataclasses gelées.
Champs exacts : ``chemin``, ``ligne``, ``motif`` ; ``accepte``, ``motif``,
``marques``. Aucun autre champ. Aucune exception hors ``RefusReseau``
quand la garde refuse un appel.

Motifs statiques, rang croissant : ``illisible``, ``url``, ``sdk``,
``optin``, ``http``. Tri des marques : chemin, ligne, rang. ``motif`` du
résultat est celui de la première marque, ou ``""``. ``accepte`` est le
booléen vrai seulement sans marque. Deux appels donnent le même résultat.

Une URL réelle porte ``http://`` ou ``https://`` et un hôte d'au moins
deux étiquettes, ou une adresse IP. Une étiquette ``example`` ou
``invalid`` écarte l'hôte. Un hôte d'une seule étiquette n'est pas une
URL réelle. Un SDK modèle est un import (ligne ``import`` / ``from``,
ou ``import_module``) dont le module est l'un des noms fermés, ou dont
le nom complet est ``google.generativeai``. Un opt-in est un identifiant
qui joint un verbe d'autorisation (``allow``, ``enable``, ``autoriser``,
``permit``, ``optin``, ``opt_in``, ``bypass``, ``disable``, ``skip``) et
un mot de réseau (``network``, ``reseau``, ``egress``, ``http``,
``online``), dans un sens ou dans l'autre, avec au plus un tiret bas ou
un trait d'union entre les deux. ``http`` statique : ``urlopen``,
``urllib``, ``http.client``, ``httpx``, ``requests`` ou
``create_connection``.

Entrée ``str`` ou ``bytes`` : nom ``chemin``. Octets non UTF-8 :
``illisible``, ligne 0, sans analyser le reste. Fichier : ce fichier
seul, ``chemin`` = nom. Chemin absent ou OSError : ``illisible``, ligne
0, nom du fichier, jamais de chemin absolu. Répertoire qui contient
``scripts/ci/`` ou ``.github/workflows/ci.yml`` : dépôt. Sinon, fichiers
réguliers ``*.py``, ``*.yml`` et ``*.yaml`` du premier niveau, noms
triés, sous-répertoires ignorés.

Dépôt : ``.github/workflows/ci.yml`` s'il existe, ``tests/conftest.py``
s'il existe, chaque ``*.py`` du premier niveau de ``scripts/ci/``, puis
les modules locaux importés, en transitif. ``import a.b`` et
``from a.b import c`` suivent ``a.b`` et les paquets parents résolus
sous ``src/`` ou ``scripts/``. Le nom ``c`` n'est pas suivi. Un autre
workflow n'est pas sur le chemin. Un fichier non importé non plus.
Marque d'un fichier de dépôt : chemin relatif posix depuis la racine.

``rendre`` produit ``motif chemin:ligne`` et un saut de ligne par
marque, ou ``""``. Aucune sortie ne contient la valeur. Pas d'écriture.
Pas de réseau. Pas de sous-processus. Le source du module ne contient
ni ``subprocess``, ni ``urlopen``, ni ``httpx``, ni ``requests``, ni
``write_text``, ni ``write_bytes``, ni ``open(``.

``activer_garde`` refuse, avant toute résolution de nom, une connexion
dont l'hôte n'est pas une adresse de bouclage, et un import de SDK.
Une adresse de socket Unix reste autorisée. Poser une variable d'opt-in
ne change pas le refus.
"""

from __future__ import annotations

import ast
import importlib
import os
import socket
import tempfile
import unittest
from pathlib import Path

from brain_core.pas_reseau_ci import (
    ControleReseau,
    Marque,
    RefusReseau,
    activer_garde,
    controler_chemin,
    rendre,
)


ROOT = Path(__file__).resolve().parent
REPO = ROOT.parents[2]
MODULE = REPO / "src" / "brain_core" / "pas_reseau_ci.py"
_MOTIFS = ("illisible", "url", "sdk", "optin", "http")
_INTERDITS = (
    "subprocess",
    "urlopen",
    "httpx",
    "requests",
    "write_text",
    "write_bytes",
    "open(",
)


def _scheme() -> str:
    return "https" + "://"


def _hote_reel() -> str:
    return "api" + "." + "github" + "." + "com"


def _url_reelle() -> str:
    return _scheme() + _hote_reel() + "/v1"


def _url_reservee() -> str:
    return _scheme() + "example" + "." + "invalid" + "/note"


def _url_courte() -> str:
    return _scheme() + "x" + "/note"


def _sdk() -> str:
    return "open" + "ai"


def _optin() -> str:
    return "AUTORISER" + "_RESEAU"


def _appel_http() -> str:
    return "urllib" + ".request." + "url" + "open"


def _triples(result: ControleReseau) -> tuple[tuple[str, int, str], ...]:
    return tuple((item.chemin, item.ligne, item.motif) for item in result.marques)


def _fichier(dossier: Path, relatif: str, contenu: str) -> None:
    path = dossier / relatif
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(contenu, encoding="utf-8")


class TestS2PasReseauCiAcceptance(unittest.TestCase):
    def test_champs(self) -> None:
        self.assertTrue(issubclass(RefusReseau, Exception))
        for classe, champs in (
            (Marque, {"chemin", "ligne", "motif"}),
            (ControleReseau, {"accepte", "motif", "marques"}),
        ):
            self.assertTrue(classe.__dataclass_params__.frozen)
            self.assertEqual(set(classe.__dataclass_fields__), champs)

    def test_reservee_et_courte(self) -> None:
        for contenu in (_url_reservee(), _url_courte(), ""):
            with self.subTest(taille=len(contenu)):
                result = self._texte(contenu)
                self.assertIs(result.accepte, True)
                self.assertEqual(rendre(result), "")

    def test_url_reelle(self) -> None:
        result = self._texte("voir " + _url_reelle() + "\n")
        self.assertEqual(_triples(result), (("chemin", 1, "url"),))
        self.assertEqual(result.motif, "url")
        self.assertIs(result.accepte, False)

    def test_sdk_optin_http(self) -> None:
        cas = (
            ("import " + _sdk() + "\n", "sdk"),
            ("os.getenv('" + _optin() + "')\n", "optin"),
            (_appel_http() + "()\n", "http"),
        )
        for contenu, motif in cas:
            with self.subTest(motif=motif):
                result = self._texte(contenu)
                self.assertEqual(_triples(result), (("chemin", 1, motif),))
                self.assertEqual(result.motif, motif)

    def test_deux_motifs(self) -> None:
        ligne = "import " + _sdk() + "  # " + _url_reelle()
        result = self._texte(ligne + "\n" + _optin() + " = '1'\n")
        self.assertEqual(
            _triples(result),
            (("chemin", 1, "url"), ("chemin", 1, "sdk"), ("chemin", 2, "optin")),
        )
        self.assertEqual(result.motif, "url")

    def test_hors_chemin(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _fichier(root, "scripts/ci/entree.py", "x = 1\n")
            _fichier(root, "hors.py", _url_reelle() + "\n")
            _fichier(root, ".github/workflows/autre.yml", _url_reelle() + "\n")
            result = self._appel(root, (_url_reelle(),))
        self.assertIs(result.accepte, True)

    def test_import_suivi(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _fichier(root, "scripts/ci/entree.py", "from brain_core.cible import marque\n")
            _fichier(root, "src/brain_core/__init__.py", "")
            _fichier(root, "src/brain_core/cible.py", _url_reelle() + "\n")
            _fichier(root, "src/brain_core/hors.py", _url_reelle() + "\n")
            result = self._appel(root, (_url_reelle(),))
        self.assertEqual(_triples(result), (("src/brain_core/cible.py", 1, "url"),))
        self.assertNotIn(tmp, rendre(result))

    def test_workflow_et_conftest(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _fichier(root, "scripts/ci/entree.py", "x = 1\n")
            _fichier(root, ".github/workflows/ci.yml", "env:\n  " + _optin() + ": '1'\n")
            _fichier(root, "tests/conftest.py", "import " + _sdk() + "\n")
            result = self._appel(root, (_optin(), _sdk()))
        self.assertEqual(
            _triples(result),
            (
                (".github/workflows/ci.yml", 2, "optin"),
                ("tests/conftest.py", 1, "sdk"),
            ),
        )

    def test_niveau_seul(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _fichier(root, "note.py", _url_reelle() + "\n")
            (root / "sous").mkdir()
            _fichier(root, "sous/cache.py", _url_reelle() + "\n")
            result = self._appel(root, (_url_reelle(),))
        self.assertEqual(_triples(result), (("note.py", 1, "url"),))

    def test_illisible(self) -> None:
        brut = self._appel(b"\xff", ())
        self.assertEqual(_triples(brut), (("chemin", 0, "illisible"),))
        absent = ROOT / "absent.py"
        self.assertFalse(absent.exists())
        manquant = self._appel(absent, ())
        self.assertEqual(_triples(manquant), (("absent.py", 0, "illisible"),))
        self.assertNotIn(str(ROOT), rendre(manquant))
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "bloque.py"
            path.write_text("x = 1\n", encoding="utf-8")
            path.chmod(0)
            try:
                bloque = self._appel(path, ())
            finally:
                path.chmod(0o644)
        self.assertEqual(_triples(bloque), (("bloque.py", 0, "illisible"),))

    def test_rejeu_et_depot(self) -> None:
        texte = _url_reelle() + "\n"
        self.assertEqual(_triples(self._texte(texte)), _triples(self._texte(texte)))
        depot = self._appel(REPO, ())
        self.assertIs(depot.accepte, True)
        self.assertEqual(rendre(depot), "")
        self.assertEqual(_triples(self._appel(REPO, ())), _triples(depot))

    def test_garde_http_et_modele(self) -> None:
        activer_garde()
        activer_garde()
        hote = "refus" + "." + "invalid"
        with self.assertRaises(RefusReseau) as http:
            socket.create_connection((hote, 9))
        self.assertEqual(http.exception.motif, "http")
        self.assertNotIn(hote, str(http.exception))
        self.assertNotIn(hote, repr(http.exception))
        nom = _sdk()
        with self.assertRaises(RefusReseau) as modele:
            importlib.import_module(nom)
        self.assertEqual(modele.exception.motif, "modele")
        self.assertNotIn(nom, str(modele.exception))

    def test_optin_ignore_et_unix(self) -> None:
        nom = _optin()
        os.environ[nom] = "1"
        try:
            activer_garde()
            hote = "refus" + "." + "invalid"
            with self.assertRaises(RefusReseau) as caught:
                socket.create_connection((hote, 9))
            self.assertEqual(caught.exception.motif, "http")
            self.assertNotIn(nom, str(caught.exception))
        finally:
            os.environ.pop(nom, None)
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "prise"
            serveur = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            try:
                serveur.bind(os.fsencode(path))
                serveur.listen(1)
                client = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
                try:
                    client.connect(os.fsencode(path))
                finally:
                    client.close()
            finally:
                serveur.close()

    def test_module_ferme(self) -> None:
        texte = MODULE.read_text(encoding="utf-8")
        for interdit in _INTERDITS:
            self.assertNotIn(interdit, texte)
        ast.parse(texte)

    def _texte(self, contenu: str) -> ControleReseau:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "note.py"
            path.write_text(contenu, encoding="utf-8")
            return self._appel(path, (_url_reelle(), _sdk(), _optin(), _hote_reel()))

    def _appel(self, source: str | bytes | Path, valeurs: tuple[str, ...]) -> ControleReseau:
        sauves = (socket.socket, socket.create_connection, socket.getaddrinfo)
        appels: list[str] = []

        def _boom(*_args: object, **_kwargs: object) -> None:
            appels.append("socket")
            raise OSError("socket")

        socket.socket = _boom  # type: ignore[misc, assignment]
        socket.create_connection = _boom  # type: ignore[assignment]
        socket.getaddrinfo = _boom  # type: ignore[assignment]
        try:
            result = controler_chemin(source)
        finally:
            socket.socket, socket.create_connection, socket.getaddrinfo = sauves
        self.assertEqual(appels, [])
        self.assertIs(result.accepte, len(result.marques) == 0)
        if result.marques:
            self.assertEqual(result.motif, result.marques[0].motif)
        else:
            self.assertEqual(result.motif, "")
        rendu = rendre(result)
        blob = "\n".join((rendu, str(result), repr(result)))
        self.assertNotIn(str(REPO), blob)
        for value in valeurs:
            self.assertNotIn(value, blob)
        for marque in result.marques:
            self.assertIn(marque.motif, _MOTIFS)
            self.assertNotIn("..", marque.chemin)
        clefs = [
            (item.chemin, item.ligne, _MOTIFS.index(item.motif)) for item in result.marques
        ]
        self.assertEqual(clefs, sorted(clefs))
        if result.marques:
            lignes = [f"{item.motif} {item.chemin}:{item.ligne}" for item in result.marques]
            self.assertEqual(rendu, "\n".join(lignes) + "\n")
        else:
            self.assertEqual(rendu, "")
        return result
