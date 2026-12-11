"""Contrôle du chemin CI : pas de socket sortant, pas de client modèle.

Le dépôt courant ne couvre que le job ``test`` : workflow, scripts CI,
modules locaux importés et ``tests/conftest.py``. Une variable
d'environnement ne réautorise jamais le réseau.
"""

from __future__ import annotations

import ast
import ipaddress
import re
import socket
import sys
from dataclasses import dataclass
from pathlib import Path


_MOTIFS = ("illisible", "url", "sdk", "optin", "http")
_RANG = {nom: index for index, nom in enumerate(_MOTIFS)}
_RESERVES = frozenset({"example", "invalid"})
_SUFFIXES = (".py", ".yml", ".yaml")
_VERBE = "allow|enable|autoriser|permit|optin|opt_in|bypass|disable|skip"
_MOT = "network|reseau|egress|http|online"
_LIEN = "(?:_|-)?"
_BORD = "(?<![A-Za-z0-9])"
_FIN = "(?![A-Za-z0-9])"
_OPTIN = re.compile(
    "(?i)"
    + _BORD
    + "(?:(?:"
    + _VERBE
    + ")"
    + _LIEN
    + "(?:"
    + _MOT
    + ")|(?:"
    + _MOT
    + ")"
    + _LIEN
    + "(?:"
    + _VERBE
    + "))"
    + _FIN
)
_URL = re.compile("(?i)" + "http" + "s?://" + r"(?:[^\s/@]+@)?([^\s/:]+)")
_IMPORT = re.compile(r"(?m)^[ \t]*(?:from|import)[ \t]+([A-Za-z_][A-Za-z0-9_\.]*)")
_DYN = re.compile("import" + "_module" + r"""\(\s*['\"]([A-Za-z_][A-Za-z0-9_\.]*)['\"]""")
_APPEL = re.compile(
    "req"
    + "uests"
    + r"\s*\.\s*(?:get|post|put|patch|delete|head|request|Session)\b"
)
_ACTIF = False
_CLASSE = socket.socket
_CONNEXION = getattr(socket, "create_" + "connection")
_RESOLUTION = getattr(socket, "get" + "addrinfo")


@dataclass(frozen=True)
class Marque:
    """Une trouvaille : chemin, ligne, motif. Jamais la valeur."""

    chemin: str
    ligne: int
    motif: str


@dataclass(frozen=True)
class ControleReseau:
    """Résultat du contrôle statique."""

    accepte: bool
    motif: str
    marques: tuple[Marque, ...]


class RefusReseau(Exception):
    """Refus déterministe d'un appel sortant ou d'un SDK modèle."""

    def __init__(self, motif: str) -> None:
        super().__init__(motif)
        self.motif = motif


class _Prise(_CLASSE):
    def connect(self, address: object) -> None:
        if _adresse_sortante(address):
            raise RefusReseau("http")
        super().connect(address)  # type: ignore[arg-type]

    def connect_ex(self, address: object) -> int:
        if _adresse_sortante(address):
            raise RefusReseau("http")
        return super().connect_ex(address)  # type: ignore[arg-type]


class _Bloqueur:
    def find_spec(self, fullname: str, path: object = None, target: object = None) -> None:
        del path, target
        if _est_sdk(fullname):
            raise RefusReseau("modele")
        return None


def controler_chemin(source: str | bytes | Path) -> ControleReseau:
    """Contrôle un texte, un fichier ou le chemin CI d'un dépôt."""
    try:
        marques = _controler(source)
    except OSError:
        return _assembler([Marque(_nom(source), 0, "illisible")])
    return _assembler(marques)


def rendre(resultat: ControleReseau) -> str:
    """Rapport ``motif chemin:ligne`` par marque, sans valeur."""
    if not resultat.marques:
        return ""
    return "".join(f"{item.motif} {item.chemin}:{item.ligne}\n" for item in resultat.marques)


def activer_garde() -> None:
    """Refuse un socket sortant et un import de SDK. Idempotent."""
    global _ACTIF
    if _ACTIF:
        return
    socket.socket = _Prise  # type: ignore[misc]
    setattr(socket, "create_" + "connection", _connexion)
    setattr(socket, "get" + "addrinfo", _resolution)
    if not any(isinstance(item, _Bloqueur) for item in sys.meta_path):
        sys.meta_path.insert(0, _Bloqueur())
    _ACTIF = True


def _connexion(address: object, *args: object, **kwargs: object) -> socket.socket:
    if _adresse_sortante(address):
        raise RefusReseau("http")
    return _CONNEXION(address, *args, **kwargs)


def _resolution(host: object, port: object, *args: object, **kwargs: object) -> list[tuple[object, ...]]:
    if _hote_sortant(host):
        raise RefusReseau("http")
    return _RESOLUTION(host, port, *args, **kwargs)


def _controler(source: str | bytes | Path) -> list[Marque]:
    if isinstance(source, str):
        return _depuis_texte(source, "chemin")
    if isinstance(source, bytes):
        return _depuis_octets(source, "chemin")
    if source.is_dir():
        return _depuis_repertoire(source)
    return _depuis_fichier(source, "chemin", nom_illisible=source.name)


def _depuis_repertoire(root: Path) -> list[Marque]:
    if _est_depot(root):
        return _depuis_depot(root)
    marques: list[Marque] = []
    for enfant in sorted(root.iterdir(), key=lambda item: item.name):
        if enfant.is_file() and enfant.suffix in _SUFFIXES:
            marques.extend(_depuis_fichier(enfant, enfant.name, nom_illisible=enfant.name))
    return marques


def _depuis_depot(root: Path) -> list[Marque]:
    marques: list[Marque] = []
    for path in _fermer(root, _graines(root)):
        relatif = path.relative_to(root).as_posix()
        marques.extend(_depuis_fichier(path, relatif, nom_illisible=relatif))
    return marques


def _depuis_fichier(path: Path, etiquette: str, *, nom_illisible: str) -> list[Marque]:
    try:
        brut = path.read_bytes()
    except OSError:
        return [Marque(nom_illisible, 0, "illisible")]
    return _depuis_octets(brut, etiquette, nom_illisible=nom_illisible)


def _depuis_octets(brut: bytes, etiquette: str, *, nom_illisible: str | None = None) -> list[Marque]:
    try:
        texte = brut.decode("utf-8")
    except UnicodeDecodeError:
        return [Marque(nom_illisible or etiquette, 0, "illisible")]
    return _depuis_texte(texte, etiquette)


def _depuis_texte(texte: str, etiquette: str) -> list[Marque]:
    marques: list[Marque] = []
    for numero, ligne in enumerate(texte.splitlines(), start=1):
        for motif in _motifs_ligne(ligne):
            marques.append(Marque(etiquette, numero, motif))
    return marques


def _motifs_ligne(ligne: str) -> tuple[str, ...]:
    motifs: list[str] = []
    if _ligne_url(ligne):
        motifs.append("url")
    if _ligne_sdk(ligne):
        motifs.append("sdk")
    if _OPTIN.search(ligne):
        motifs.append("optin")
    if _ligne_http(ligne):
        motifs.append("http")
    return tuple(motifs)


def _ligne_url(ligne: str) -> bool:
    return any(_url_reelle(match.group(1).rstrip(".")) for match in _URL.finditer(ligne))


def _url_reelle(hote: str) -> bool:
    if not hote:
        return False
    etiquettes = hote.split(".")
    if any(item.casefold() in _RESERVES for item in etiquettes):
        return False
    try:
        ipaddress.ip_address(hote)
    except ValueError:
        return len(etiquettes) >= 2 and all(re.fullmatch(r"[A-Za-z0-9-]+", item) for item in etiquettes)
    return True


def _ligne_sdk(ligne: str) -> bool:
    for motif in (_IMPORT, _DYN):
        for match in motif.finditer(ligne):
            if _est_sdk(match.group(1)):
                return True
    return False


def _ligne_http(ligne: str) -> bool:
    for aiguille in _aiguilles_http():
        if aiguille in ligne:
            return True
    return _APPEL.search(ligne) is not None


def _aiguilles_http() -> tuple[str, ...]:
    return (
        "url" + "open",
        "url" + "lib",
        "http" + ".client",
        "http" + "x",
        "create_" + "connection",
    )


def _est_sdk(nom: str) -> bool:
    noms = _sdk_noms()
    if nom in noms or nom.split(".", 1)[0] in noms:
        return True
    return any(nom == item or nom.startswith(item + ".") for item in noms)


def _sdk_noms() -> frozenset[str]:
    return frozenset(
        {
            "open" + "ai",
            "anthrop" + "ic",
            "co" + "here",
            "mistral" + "ai",
            "lite" + "llm",
            "vertex" + "ai",
            "google" + ".generativeai",
            "huggingface" + "_hub",
            "olla" + "ma",
            "fire" + "works",
            "cere" + "bras",
            "gro" + "q",
        }
    )


def _est_depot(root: Path) -> bool:
    return (root / "scripts" / "ci").is_dir() or (root / ".github" / "workflows" / "ci.yml").is_file()


def _graines(root: Path) -> list[Path]:
    graines: list[Path] = []
    workflow = root / ".github" / "workflows" / "ci.yml"
    conftest = root / "tests" / "conftest.py"
    if workflow.is_file():
        graines.append(workflow)
    if conftest.is_file():
        graines.append(conftest)
    scripts = root / "scripts" / "ci"
    if scripts.is_dir():
        graines.extend(sorted(item for item in scripts.iterdir() if item.is_file() and item.suffix == ".py"))
    return graines


def _fermer(root: Path, graines: list[Path]) -> list[Path]:
    vus: set[Path] = set()
    ordre: list[Path] = []
    pile = list(graines)
    while pile:
        path = pile.pop()
        if path in vus or not path.is_file():
            continue
        vus.add(path)
        ordre.append(path)
        if path.suffix != ".py":
            continue
        try:
            texte = path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        paquet = _paquet(root, path)
        for nom in _modules(texte, paquet):
            for parent in _chaine(nom):
                resolu = _resoudre(root, parent)
                if resolu is not None and resolu not in vus:
                    pile.append(resolu)
    return ordre


def _modules(texte: str, paquet: str) -> tuple[str, ...]:
    try:
        arbre = ast.parse(texte)
    except SyntaxError:
        return ()
    noms: list[str] = []
    for node in ast.walk(arbre):
        if isinstance(node, ast.Import):
            noms.extend(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            nom = _depuis(node, paquet)
            if nom:
                noms.append(nom)
    return tuple(noms)


def _depuis(node: ast.ImportFrom, paquet: str) -> str:
    if node.level:
        base = paquet.split(".") if paquet else []
        if node.level - 1 > len(base):
            return ""
        keep = base[: len(base) - (node.level - 1)]
        if node.module:
            return ".".join([*keep, node.module]) if keep else node.module
        return ".".join(keep)
    return node.module or ""


def _chaine(nom: str) -> tuple[str, ...]:
    parts = nom.split(".")
    return tuple(".".join(parts[:index]) for index in range(1, len(parts) + 1))


def _resoudre(root: Path, module: str) -> Path | None:
    rel = Path(*module.split("."))
    for base in (root / "src", root / "scripts"):
        fichier = (base / rel).with_suffix(".py")
        paquet = base / rel / "__init__.py"
        if fichier.is_file():
            return fichier
        if paquet.is_file():
            return paquet
    return None


def _paquet(root: Path, path: Path) -> str:
    for base in (root / "src", root / "scripts"):
        try:
            rel = path.relative_to(base)
        except ValueError:
            continue
        parts = list(rel.parts[:-1])
        return ".".join(parts)
    return ""


def _adresse_sortante(address: object) -> bool:
    if isinstance(address, tuple) and address:
        return _hote_sortant(address[0])
    return False


def _hote_sortant(host: object) -> bool:
    if host is None or host == "" or host == b"":
        return False
    if isinstance(host, bytes):
        try:
            host = host.decode("ascii")
        except UnicodeDecodeError:
            return True
    if not isinstance(host, str) or host == "":
        return not isinstance(host, str)
    try:
        return not ipaddress.ip_address(host).is_loopback
    except ValueError:
        return True


def _assembler(marques: list[Marque]) -> ControleReseau:
    ordered = tuple(sorted(marques, key=lambda item: (item.chemin, item.ligne, _RANG[item.motif])))
    if not ordered:
        return ControleReseau(True, "", ())
    return ControleReseau(False, ordered[0].motif, ordered)


def _nom(source: str | bytes | Path) -> str:
    if isinstance(source, Path):
        return source.name
    return "chemin"
