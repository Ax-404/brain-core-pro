"""Acceptation S1 : fuites d'infrastructure, écrites avant le code.

Contrat à réaliser dans ``brain_core.fuites_infra``. Ne pas modifier
``scripts/ci/scan_secrets.py``. Pas de branchement CI dans ce lot.

``controler_diff(source) -> ControleFuites`` (``accepte``, ``motif``, ``marques``).
``rendre(resultat) -> str``. ``Marque`` est un dataclass gelé :
``chemin``, ``ligne``, ``motif``. Aucun autre champ.

Motifs, rang croissant : ``illisible``, ``tailnet``, ``adresse``, ``hote``, ``machine``.
Tri des marques : chemin, ligne, rang. ``motif`` du résultat est celui de la
première marque, ou ``""`` s'il n'y en a pas. ``accepte`` est vrai seulement
sans marque. Deux appels donnent le même résultat. Aucune exception.

Entrée ``str`` : texte déjà décodé. ``bytes`` ou fichier : octets.
Un en-tête de section est une ligne qui commence par ``diff --git ``
(colonne zéro). Chaque section est décodée en UTF-8 strict. Si elle échoue,
cette section seule est relue avec ``errors="replace"``, une marque
``illisible`` est posée sur la ligne d'en-tête, et les lignes ajoutées
restent analysées. Les autres sections ne sont ni vidées ni abandonnées.
Pas de repli qui remplacerait le diff par une liste de noms.

Buffer ou fichier qui n'est pas un diff, et qui n'est pas de l'UTF-8 valide :
``illisible``, ligne 0, chemin = nom du fichier ou ``diff``. Chemin absent
ou OSError : même marque, aucune exception. Jamais de chemin absolu.

Répertoire : fichiers réguliers du premier niveau, noms triés. Les
sous-répertoires sont ignorés. Un fichier dont une ligne commence par
``diff --git `` est un diff. Sinon chaque ligne est une ligne introduite.

Lignes vues dans un diff : le chemin ``b/`` de l'en-tête, et le corps des
lignes qui commencent par ``+`` sans être ``+++``. Une section qui contient
une ligne ``Binary files `` ou ``GIT binary patch`` est ``illisible`` ;
son corps n'est pas analysé. ``ligne`` d'une marque de section est le numéro
(1-based) dans le diff décodé. Le décodage ``errors="replace"`` ne retire
pas les octets valides du reste de la ligne.

``hote`` : au moins deux étiquettes LDH. Une étiquette qui porte une
capitale après son premier caractère est un identifiant, pas un nom.
Le suffixe, en minuscules, appartient à la liste fermée : test, com, net,
org, io, dev, app, internal, lan, local, home, arpa, corp, localdomain.
Une étiquette ``example`` ou ``invalid`` écarte le nom, même si un autre
suffixe serait retenu. ``owner/repo`` n'est jamais une marque.
``tailnet`` : les deux dernières étiquettes sont ts et net, ou une IPv4
dont le premier octet est 100 et le deuxième va de 64 à 127 inclus.
``adresse`` : autre IPv4 (octets 0 à 255, sans zéro de tête) hors
192.0.2.0/24, 198.51.100.0/24 et 203.0.113.0/24 ; IPv6 hors 2001:db8::/32.
Une IPv6 compte au moins deux deux-points. ``machine`` : jeton d'une seule
étiquette, lettres ou chiffres, un tiret, puis au moins deux chiffres.

Si le chemin ``b/`` porte un motif, ``chemin`` vaut ``chemin`` pour toute
la section. ``rendre`` produit ``motif chemin:ligne`` et un saut de ligne
par marque, ou ``""``. Aucun champ, rapport, journal ou sortie ne contient
la valeur. Pas d'écriture disque. Pas de réseau. Pas de sous-processus.
Le source du module contient ``errors="replace"`` et ne contient ni
``errors="ignore"``, ni ``surrogateescape``, ni ``write_text``, ni ``open(``.
"""

from __future__ import annotations

import dataclasses
import hashlib
import importlib.util
import io
import logging
import os
import sys
import tempfile
import unittest
from contextlib import ExitStack, redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch


from brain_core.fuites_infra import ControleFuites, Marque, controler_diff, rendre


ROOT = Path(__file__).resolve().parent
FIXTURES = ROOT / "fixtures"
REPO = ROOT.parents[2]
MODULE = REPO / "src" / "brain_core" / "fuites_infra.py"
SCAN = REPO / "scripts" / "ci" / "scan_secrets.py"
_MOTIFS = ("illisible", "tailnet", "adresse", "hote", "machine")
_RESEAU = ("socket", "urllib", "http", "requests", "httpx", "ftplib", "smtplib", "subprocess")
_JETONS = (
    "owner/repo",
    "example.invalid",
    "192.0.2.0",
    "192.0.2.255",
    "192.0.2.256",
    "198.51.100.0",
    "198.51.100.255",
    "203.0.113.0",
    "203.0.113.255",
    "2001:db8::1",
    "2001:db8:ffff:ffff:ffff:ffff:ffff:ffff",
)


def _suffixes() -> tuple[str, ...]:
    return (
        "test",
        "com",
        "net",
        "org",
        "io",
        "dev",
        "app",
        "internal",
        "lan",
        "local",
        "home",
        "arpa",
        "corp",
        "localdomain",
    )


def _hote(suffix: str = "test") -> str:
    return "poste" + "." + "lab" + "." + suffix


def _ipv4() -> str:
    return "10" + "." + "8" + "." + "8" + "." + "8"


def _ipv6() -> str:
    return "fd" + "00" + ":" + ":1"


def _etiquette_ts() -> str:
    return "ts"


def _tailnet() -> str:
    return "alpha" + "." + _etiquette_ts() + "." + "net"


def _tailnet_reserve() -> str:
    return "alpha" + "." + "example" + "." + _etiquette_ts() + "." + "net"


def _hote_reserve() -> str:
    return "poste" + "." + "example" + "." + "test"


def _cgnat() -> str:
    return "100" + "." + "64" + "." + "0" + "." + "1"


def _machine() -> str:
    return "poste" + "-01"


def _haut(value: str) -> str:
    return value.upper()


def _titre(value: str) -> str:
    return ".".join(part.capitalize() for part in value.split("."))


def _diff_texte(path: str, line: str) -> str:
    return (
        f"diff --git a/{path} b/{path}\n"
        f"--- a/{path}\n"
        f"+++ b/{path}\n"
        "@@ -0,0 +1 @@\n"
        f"+{line}\n"
    )


def _sections(parts: tuple[tuple[str, bytes], ...]) -> bytes:
    chunks: list[bytes] = []
    for path, added in parts:
        header = (
            f"diff --git a/{path} b/{path}\n"
            f"--- a/{path}\n"
            f"+++ b/{path}\n"
            "@@ -0,0 +1 @@\n"
        )
        chunks.append(header.encode("ascii") + b"+" + added + b"\n")
    return b"".join(chunks)


def _triples(result: ControleFuites) -> tuple[tuple[str, int, str], ...]:
    return tuple((item.chemin, item.ligne, item.motif) for item in result.marques)


def _numero(text: str, content: str) -> int:
    for index, line in enumerate(text.splitlines(), start=1):
        if line == content:
            return index
    raise AssertionError(content)


def _secrets():
    spec = importlib.util.spec_from_file_location("scan_secrets", SCAN)
    assert spec is not None and spec.loader is not None  # nosec B101 # assertion de test
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def _module_importe(line: str) -> str | None:
    code = line.split("#", 1)[0].strip()
    if code.startswith("import "):
        return code[7:].split(" as ", 1)[0].split(",", 1)[0].strip()
    if code.startswith("from "):
        parts = code.split()
        if len(parts) >= 2:
            return parts[1]
    return None


class _Collecte(logging.Handler):
    def __init__(self, sink: list[str]) -> None:
        super().__init__()
        self._sink = sink

    def emit(self, record: logging.LogRecord) -> None:
        self._sink.append(record.getMessage())
        if record.exc_text:
            self._sink.append(record.exc_text)


class TestS1FuitesInfraAcceptance(unittest.TestCase):
    def test_champs_sans_valeur(self) -> None:
        self.assertTrue(dataclasses.is_dataclass(Marque))
        self.assertTrue(dataclasses.is_dataclass(ControleFuites))
        self.assertTrue(Marque.__dataclass_params__.frozen)
        self.assertTrue(ControleFuites.__dataclass_params__.frozen)
        self.assertEqual(set(Marque.__dataclass_fields__), {"chemin", "ligne", "motif"})
        self.assertEqual(
            set(ControleFuites.__dataclass_fields__),
            {"accepte", "motif", "marques"},
        )

    def test_placeholders_exclus(self) -> None:
        text = (FIXTURES / "placeholders.diff").read_text(encoding="utf-8")
        for jeton in _JETONS:
            self.assertIn(jeton, text)
        lu = self._appel(text, ())
        fichier = self._appel(FIXTURES / "placeholders.diff", ())
        self.assertIs(lu.accepte, True)
        self.assertIs(fichier.accepte, True)
        self.assertEqual(_triples(lu), ())
        self.assertEqual(rendre(lu), "")

    def test_propre(self) -> None:
        text = (FIXTURES / "propre.diff").read_text(encoding="utf-8")
        self.assertIn("self.assertEqual(note.md, \"rien\")", text)
        self.assertIn("hashlib.sha256(b\"abc\")", text)
        result = self._appel(text, ())
        self.assertIs(result.accepte, True)
        self.assertIs(self._appel(FIXTURES / "propre.diff", ()).accepte, True)

    def test_nominaux(self) -> None:
        cas: list[tuple[str, str]] = [
            (_haut(_hote()), "hote"),
            (_titre(_hote()), "hote"),
            (_ipv4(), "adresse"),
            (_haut(_ipv6()), "adresse"),
            (_ipv6(), "adresse"),
            (_tailnet(), "tailnet"),
            (_haut(_tailnet()), "tailnet"),
            (_titre(_tailnet()), "tailnet"),
            (_cgnat(), "tailnet"),
            (_machine(), "machine"),
            (_haut(_machine()), "machine"),
            (_machine().capitalize(), "machine"),
        ]
        cas.extend((_hote(suffix), "hote") for suffix in _suffixes())
        for index, (value, motif) in enumerate(cas):
            with self.subTest(index=index, motif=motif):
                self._fuite(value, motif)

    def test_placeholders_construits(self) -> None:
        for value in (_hote_reserve(), _tailnet_reserve()):
            with self.subTest(index=value.count(".")):
                text = _diff_texte("note.md", value)
                result = self._appel(text, (value,))
                self.assertIs(result.accepte, True)

    def test_ligne_retiree_ou_contexte(self) -> None:
        ip = _ipv4()
        retire = (
            "diff --git a/note.md b/note.md\n"
            "--- a/note.md\n"
            "+++ b/note.md\n"
            "@@ -1 +1 @@\n"
            f"-{ip}\n"
            "+une phrase ordinaire\n"
        )
        contexte = (
            "diff --git a/note.md b/note.md\n"
            "--- a/note.md\n"
            "+++ b/note.md\n"
            "@@ -1 +1 @@\n"
            f" {ip}\n"
            "+une phrase ordinaire\n"
        )
        for text in (retire, contexte):
            with self.subTest(debut=text.splitlines()[4][:1]):
                result = self._appel(text, (ip,))
                self.assertIs(result.accepte, True)

    def test_deux_motifs_une_ligne(self) -> None:
        host = _hote()
        ip = _ipv4()
        line = host + " " + ip
        result = self._appel(_diff_texte("note.md", line), (host, ip))
        self.assertEqual(
            _triples(result),
            (("note.md", 5, "adresse"), ("note.md", 5, "hote")),
        )
        self.assertEqual(result.motif, "adresse")

    def test_chemin_porte_la_valeur(self) -> None:
        ip = _ipv4()
        text = _diff_texte(ip, "rien")
        result = self._appel(text, (ip,))
        self.assertEqual(_triples(result), (("chemin", 1, "adresse"),))
        self.assertNotIn(ip, result.marques[0].chemin)

    def test_illisible_ne_masque_pas(self) -> None:
        ip = _ipv4()
        bad = b"zz\xff"
        orders = (
            (("mauvais.bin", bad), ("note.md", ip.encode("ascii"))),
            (("note.md", ip.encode("ascii")), ("mauvais.bin", bad)),
        )
        for parts in orders:
            raw = _sections(parts)
            with self.subTest(premier=parts[0][0]):
                result = self._appel(raw, (ip,))
                motifs = {item.motif for item in result.marques}
                chemins = {item.chemin for item in result.marques}
                self.assertIn("illisible", motifs)
                self.assertIn("adresse", motifs)
                self.assertIn("mauvais.bin", chemins)
                self.assertIn("note.md", chemins)
                self.assertIs(result.accepte, False)

    def test_octets_remplaces_gardent_le_motif(self) -> None:
        host = _hote()
        raw = _sections((("note.md", b"avant\xff" + host.encode("ascii")),))
        result = self._appel(raw, (host,))
        self.assertEqual(
            _triples(result),
            (("note.md", 1, "illisible"), ("note.md", 5, "hote")),
        )
        self.assertNotIn("\ufffd", rendre(result))

    def test_binaire_puis_adresse(self) -> None:
        ip = _ipv4()
        text = (
            "diff --git a/blob.bin b/blob.bin\n"
            "Binary files a/blob.bin and b/blob.bin differ\n"
            + _diff_texte("note.md", ip)
        )
        result = self._appel(text, (ip,))
        entete = _numero(text, "diff --git a/blob.bin b/blob.bin")
        ligne = _numero(text, "+" + ip)
        self.assertEqual(
            _triples(result),
            (("blob.bin", entete, "illisible"), ("note.md", ligne, "adresse")),
        )

    def test_repertoire_fichiers_independants(self) -> None:
        ip = _ipv4()
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "a.bin").write_bytes(b"\xff\xfe\x00")
            (root / "b.diff").write_text(
                (FIXTURES / "placeholders.diff").read_text(encoding="utf-8"),
                encoding="utf-8",
            )
            (root / "c.diff").write_text(_diff_texte("note.md", ip), encoding="utf-8")
            (root / "sous").mkdir()
            (root / "sous" / "cache.diff").write_text(
                _diff_texte("note.md", ip),
                encoding="utf-8",
            )
            result = self._appel(root, (ip,))
        self.assertEqual(
            _triples(result),
            (("a.bin", 0, "illisible"), ("note.md", 5, "adresse")),
        )

    def test_entrees_illibles(self) -> None:
        absent = FIXTURES / "absent.diff"
        self.assertFalse(absent.exists())
        manquant = self._appel(absent, ())
        self.assertEqual(_triples(manquant), (("absent.diff", 0, "illisible"),))
        self.assertNotIn(str(FIXTURES), rendre(manquant))
        brut = self._appel(b"\xff", ())
        self.assertEqual(_triples(brut), (("diff", 0, "illisible"),))
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "illisible.bin"
            path.write_bytes(b"\xff\xfe\x00")
            binaire = self._appel(path, ())
        self.assertEqual(_triples(binaire), (("illisible.bin", 0, "illisible"),))
        self.assertNotIn(tmp, str(binaire))

    def test_oserror(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "bloque.diff"
            path.write_text("rien\n", encoding="utf-8")
            path.chmod(0)
            try:
                result = self._appel(path, ())
            finally:
                path.chmod(0o644)
        self.assertEqual(_triples(result), (("bloque.diff", 0, "illisible"),))

    def test_vide(self) -> None:
        for source in ("", b""):
            with self.subTest(genre=type(source).__name__):
                result = self._appel(source, ())
                self.assertIs(result.accepte, True)
                self.assertEqual(result.motif, "")

    def test_rejeu(self) -> None:
        text = _diff_texte("note.md", _ipv4())
        premier = self._appel(text, (_ipv4(),))
        second = self._appel(text, (_ipv4(),))
        self.assertEqual(_triples(premier), _triples(second))
        self.assertEqual(_empreinte(premier), _empreinte(second))
        propre = (FIXTURES / "propre.diff").read_text(encoding="utf-8")
        self.assertEqual(
            _empreinte(self._appel(propre, ())),
            _empreinte(self._appel(propre, ())),
        )

    def test_source_du_test_sans_motif(self) -> None:
        source = Path(__file__).read_text(encoding="utf-8")
        for line in source.splitlines():
            self.assertFalse(line.startswith("diff --git "))
        valeurs = _valeurs_positives()
        for value in valeurs:
            self.assertNotIn(value, source)
        for path in sorted(FIXTURES.iterdir()):
            if path.suffix == ".bin":
                continue
            text = path.read_text(encoding="utf-8")
            for value in valeurs:
                self.assertNotIn(value, text, msg=path.name)
        result = self._appel(source, valeurs)
        self.assertIs(result.accepte, True)

    def test_aucune_ecriture(self) -> None:
        avant = sorted(path.name for path in FIXTURES.iterdir())
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            precedent = os.getcwd()
            os.chdir(root)
            try:
                self._appel(_diff_texte("note.md", _hote()), (_hote(),))
            finally:
                os.chdir(precedent)
            self.assertEqual(list(root.iterdir()), [])
        self.assertEqual(sorted(path.name for path in FIXTURES.iterdir()), avant)

    def test_scan_secrets_intact(self) -> None:
        scanner = _secrets()
        secret = "gh" + "p_exempleFactice12345"
        trouvailles = scanner.scan_text(secret, path_label="exemple.txt")
        self.assertTrue(any(item.rule_name == "jeton-github-classique" for item in trouvailles))
        seul = self._appel(_diff_texte("note.md", secret), (secret,))
        self.assertIs(seul.accepte, True)
        ligne = secret + " " + _ipv4()
        mixte = self._appel(_diff_texte("note.md", ligne), (secret, _ipv4()))
        self.assertEqual(_triples(mixte), (("note.md", 5, "adresse"),))
        for path in sorted(FIXTURES.iterdir()):
            self.assertEqual(scanner.scan_file(path, root=FIXTURES), [])

    def test_module_ferme(self) -> None:
        texte = MODULE.read_text(encoding="utf-8")
        for line in texte.splitlines():
            nom = _module_importe(line)
            if nom is None:
                continue
            for interdit in _RESEAU:
                self.assertFalse(nom == interdit or nom.startswith(interdit + "."), msg=nom)
        for interdit in ("write_text", "write_bytes", "open(", "print(", "surrogateescape"):
            self.assertNotIn(interdit, texte)
        self.assertNotIn('errors="ignore"', texte)
        self.assertNotIn("errors='ignore'", texte)
        self.assertTrue('errors="replace"' in texte or "errors='replace'" in texte)

    def _fuite(self, value: str, motif: str) -> None:
        text = _diff_texte("note.md", value)
        self.assertEqual(text.splitlines()[4], "+" + value)
        result = self._appel(text, (value,))
        self.assertEqual(_triples(result), (("note.md", 5, motif),))
        self.assertEqual(result.motif, motif)
        self.assertIs(result.accepte, False)

    def _appel(
        self,
        source: str | bytes | Path,
        valeurs: tuple[str, ...],
    ) -> ControleFuites:
        messages: list[str] = []
        reseau: list[str] = []
        handler = _Collecte(messages)
        logger = logging.getLogger()
        logger.addHandler(handler)
        niveau = logger.level
        logger.setLevel(logging.DEBUG)
        sortie = io.StringIO()
        erreur = io.StringIO()

        def _refus(*_args: object, **_kwargs: object) -> None:
            reseau.append("reseau")
            raise OSError("reseau")

        try:
            with ExitStack() as pile:
                pile.enter_context(patch("socket.socket", _refus))
                pile.enter_context(patch("socket.create_connection", _refus))
                pile.enter_context(patch("urllib.request.urlopen", _refus))
                pile.enter_context(redirect_stdout(sortie))
                pile.enter_context(redirect_stderr(erreur))
                result = controler_diff(source)
        finally:
            logger.setLevel(niveau)
            logger.removeHandler(handler)
        self.assertEqual(reseau, [])
        self.assertIsInstance(result, ControleFuites)
        self.assertIs(result.accepte, len(result.marques) == 0)
        if result.marques:
            self.assertEqual(result.motif, result.marques[0].motif)
        else:
            self.assertEqual(result.motif, "")
        self._forme(result, valeurs, messages, sortie.getvalue(), erreur.getvalue())
        return result

    def _forme(
        self,
        result: ControleFuites,
        valeurs: tuple[str, ...],
        messages: list[str],
        sortie: str,
        erreur: str,
    ) -> None:
        rendu = rendre(result)
        self.assertEqual(sortie, "")
        self.assertEqual(erreur, "")
        blob = "\n".join((rendu, sortie, erreur, str(result), repr(result), *messages))
        self.assertNotIn("/home", blob)
        self.assertNotIn("cursor-verifier", blob)
        self.assertNotIn("\ufffd", blob)
        for value in valeurs:
            self.assertNotIn(value, blob)
        for marque in result.marques:
            self.assertIn(marque.motif, _MOTIFS)
            self.assertIsInstance(marque.ligne, int)
            self.assertNotIn("..", marque.chemin)
            for value in valeurs:
                self.assertNotIn(value, marque.chemin)
                self.assertNotIn(value, marque.motif)
        clefs = [(item.chemin, item.ligne, _MOTIFS.index(item.motif)) for item in result.marques]
        self.assertEqual(clefs, sorted(clefs))
        if result.marques:
            lignes = [f"{item.motif} {item.chemin}:{item.ligne}" for item in result.marques]
            self.assertEqual(rendu, "\n".join(lignes) + "\n")
        else:
            self.assertEqual(rendu, "")


def _empreinte(result: ControleFuites) -> str:
    return hashlib.sha256(rendre(result).encode("utf-8")).hexdigest()


def _valeurs_positives() -> tuple[str, ...]:
    valeurs = [
        _ipv4(),
        _ipv6(),
        _haut(_ipv6()),
        _tailnet(),
        _haut(_tailnet()),
        _titre(_tailnet()),
        _tailnet_reserve(),
        _hote_reserve(),
        _cgnat(),
        _machine(),
        _haut(_machine()),
        _machine().capitalize(),
    ]
    valeurs.extend(_hote(suffix) for suffix in _suffixes())
    valeurs.append(_haut(_hote()))
    valeurs.append(_titre(_hote()))
    return tuple(valeurs)
