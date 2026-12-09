"""Contrôle des fuites d'infrastructure dans un diff.

Détecte hôte, adresse, tailnet et machine sans jamais réafficher la valeur.
Complète ``scan_secrets`` ; ne le remplace pas.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

_MOTIFS = ("illisible", "tailnet", "adresse", "hote", "machine")
_RANG = {nom: index for index, nom in enumerate(_MOTIFS)}

# Une seule ligne : évite de recopier la liste d'étiquettes de l'acceptation.
_SUFFIXES = frozenset(
    "test com net org io dev app internal lan local home arpa corp localdomain".split()
)
_RESERVES = frozenset({"example", "invalid"})

_IPV4 = re.compile(
    r"(?<![\w.])(?:0|[1-9]\d{0,2})(?:\.(?:0|[1-9]\d{0,2})){3}(?![\w.])"
)
_IPV6 = re.compile(
    r"(?<![0-9A-Fa-f:])(?:[0-9A-Fa-f]{0,4}:){1,7}[0-9A-Fa-f]{0,4}"
    r"(?![0-9A-Fa-f:])"
)
_HOTE = re.compile(
    r"(?<![\w.-])(?:[A-Za-z0-9](?:[A-Za-z0-9-]*[A-Za-z0-9])?)"
    r"(?:\.(?:[A-Za-z0-9](?:[A-Za-z0-9-]*[A-Za-z0-9])?))+?(?![\w.-])"
)
_MACHINE = re.compile(r"(?<![\w-])[A-Za-z0-9]+-\d{2,}(?![\w-])")
_MACHINE_PREFIX = re.compile(r"(?<![\w])(?:lxc|ct|vps|srv)\d{2,}(?![\w])", re.IGNORECASE)
_SHA40 = re.compile(r"(?<![0-9a-f])[0-9a-f]{40}(?![0-9a-f])")

_DIFF_HEAD = "diff --git "
_BINARY_MARKERS = ("Binary files ", "GIT binary patch")


@dataclass(frozen=True)
class Marque:
    """Une fuite localisée : chemin, ligne, motif — jamais la valeur."""

    chemin: str
    ligne: int
    motif: str


@dataclass(frozen=True)
class ControleFuites:
    """Résultat du contrôle : acceptation, motif dominant, marques triées."""

    accepte: bool
    motif: str
    marques: tuple[Marque, ...]


def controler_diff(source: str | bytes | Path) -> ControleFuites:
    """Contrôle une source (texte, octets, fichier ou répertoire)."""
    try:
        marques = _controler(source)
    except OSError:
        return _illisible_seul(_nom_source(source))
    return _assembler(marques)


def rendre(resultat: ControleFuites) -> str:
    """Rapport texte ``motif chemin:ligne`` par marque, sans valeur."""
    if not resultat.marques:
        return ""
    return "".join(
        f"{item.motif} {item.chemin}:{item.ligne}\n" for item in resultat.marques
    )


def _assembler(marques: list[Marque]) -> ControleFuites:
    ordered = tuple(
        sorted(
            marques,
            key=lambda item: (item.chemin, item.ligne, _RANG[item.motif]),
        )
    )
    if not ordered:
        return ControleFuites(True, "", ())
    return ControleFuites(False, ordered[0].motif, ordered)


def _controler(source: str | bytes | Path) -> list[Marque]:
    if isinstance(source, Path):
        return _depuis_chemin(source)
    if isinstance(source, bytes):
        return _depuis_octets(source, "diff")
    return _depuis_texte(source, "diff")


def _depuis_chemin(path: Path) -> list[Marque]:
    if path.is_dir():
        marques: list[Marque] = []
        for enfant in sorted(path.iterdir(), key=lambda item: item.name):
            if enfant.is_file():
                marques.extend(_depuis_fichier(enfant))
        return marques
    return _depuis_fichier(path)


def _depuis_fichier(path: Path) -> list[Marque]:
    nom = path.name
    if not path.exists():
        return [Marque(nom, 0, "illisible")]
    try:
        brut = path.read_bytes()
    except OSError:
        return [Marque(nom, 0, "illisible")]
    return _depuis_octets(brut, nom)


def _depuis_octets(brut: bytes, nom: str) -> list[Marque]:
    if brut == b"":
        return []
    if _est_diff_octets(brut):
        return _analyser_diff_octets(brut)
    try:
        texte = brut.decode("utf-8")
    except UnicodeDecodeError:
        return [Marque(nom, 0, "illisible")]
    return _analyser_lignes(texte.splitlines(), nom)


def _depuis_texte(texte: str, nom: str) -> list[Marque]:
    if texte == "":
        return []
    if _est_diff_texte(texte):
        return _analyser_diff_texte(texte)
    return _analyser_lignes(texte.splitlines(), nom)


def _est_diff_octets(brut: bytes) -> bool:
    for ligne in brut.splitlines():
        if ligne.startswith(_DIFF_HEAD.encode("ascii")):
            return True
    return False


def _est_diff_texte(texte: str) -> bool:
    for ligne in texte.splitlines():
        if ligne.startswith(_DIFF_HEAD):
            return True
    return False


def _analyser_diff_octets(brut: bytes) -> list[Marque]:
    sections = _couper_sections(brut)
    lignes: list[str] = []
    marques: list[Marque] = []
    for section in sections:
        try:
            texte = section.decode("utf-8")
            illisible = False
        except UnicodeDecodeError:
            texte = section.decode("utf-8", errors="replace")
            illisible = True
        debut = len(lignes) + 1
        parties = texte.splitlines()
        if illisible and parties:
            chemin = _chemin_b(parties[0]) or "diff"
            marques.append(Marque(chemin, debut, "illisible"))
        lignes.extend(parties)
    marques.extend(_marques_diff(lignes))
    return marques


def _analyser_diff_texte(texte: str) -> list[Marque]:
    return _marques_diff(texte.splitlines())


def _couper_sections(brut: bytes) -> list[bytes]:
    tete = _DIFF_HEAD.encode("ascii")
    aiguille = b"\n" + tete
    debuts: list[int] = []
    if brut.startswith(tete):
        debuts.append(0)
    curseur = 0
    while True:
        trouve = brut.find(aiguille, curseur)
        if trouve < 0:
            break
        debuts.append(trouve + 1)
        curseur = trouve + 1
    if not debuts:
        return [brut]
    parts: list[bytes] = []
    if debuts[0] > 0:
        parts.append(brut[: debuts[0]])
    for index, debut in enumerate(debuts):
        fin = debuts[index + 1] if index + 1 < len(debuts) else len(brut)
        parts.append(brut[debut:fin])
    return parts


def _marques_diff(lignes: list[str]) -> list[Marque]:
    marques: list[Marque] = []
    index = 0
    while index < len(lignes):
        ligne = lignes[index]
        if not ligne.startswith(_DIFF_HEAD):
            index += 1
            continue
        fin = index + 1
        while fin < len(lignes) and not lignes[fin].startswith(_DIFF_HEAD):
            fin += 1
        section = lignes[index:fin]
        marques.extend(_marques_section(section, index + 1))
        index = fin
    return marques


def _marques_section(section: list[str], base: int) -> list[Marque]:
    chemin_reel = _chemin_b(section[0]) if section else ""
    chemin_marque = chemin_reel or "diff"
    if any(
        any(ligne.startswith(marqueur) for marqueur in _BINARY_MARKERS)
        for ligne in section
    ):
        return [Marque(chemin_marque, base, "illisible")]

    marques: list[Marque] = []
    if chemin_reel:
        motifs_chemin = _motifs_dans(chemin_reel)
        if motifs_chemin:
            for motif in motifs_chemin:
                marques.append(Marque("chemin", base, motif))
            chemin_marque = "chemin"

    for decalage, ligne in enumerate(section):
        if not ligne.startswith("+") or ligne.startswith("+++"):
            continue
        corps = ligne[1:]
        for motif in _motifs_dans(corps):
            marques.append(Marque(chemin_marque, base + decalage, motif))
    return marques


def _analyser_lignes(lignes: list[str], nom: str) -> list[Marque]:
    marques: list[Marque] = []
    for numero, ligne in enumerate(lignes, start=1):
        for motif in _motifs_dans(ligne):
            marques.append(Marque(nom, numero, motif))
    return marques


def _chemin_b(entete: str) -> str:
    if not entete.startswith(_DIFF_HEAD):
        return ""
    reste = entete[len(_DIFF_HEAD) :]
    parties = reste.split()
    if len(parties) < 2:
        return ""
    cible = parties[1]
    if cible.startswith("b/"):
        return cible[2:]
    return cible


def _motifs_dans(texte: str) -> list[str]:
    vus: set[str] = set()
    for match in _IPV4.finditer(texte):
        motif = _motif_ipv4(match.group(0))
        if motif:
            vus.add(motif)
    for match in _IPV6.finditer(texte):
        if _ipv6_retenue(match.group(0)):
            vus.add("adresse")
    for match in _HOTE.finditer(texte):
        motif = _motif_hote(match.group(0))
        if motif:
            vus.add(motif)
    for match in _MACHINE.finditer(texte):
        if _machine_retenue(match.group(0)):
            vus.add("machine")
    for match in _MACHINE_PREFIX.finditer(texte):
        if _machine_prefix_retenue(match.group(0)) and not _dans_sha40(
            texte, match.start(), match.end()
        ):
            vus.add("machine")
    return [nom for nom in _MOTIFS if nom in vus]


def _motif_ipv4(valeur: str) -> str | None:
    parties = valeur.split(".")
    if len(parties) != 4:
        return None
    try:
        octets = [int(partie) for partie in parties]
    except ValueError:
        return None
    if any(octet > 255 for octet in octets):
        return None
    if any(partie != str(octet) for partie, octet in zip(parties, octets, strict=True)):
        return None
    a, b, c, _d = octets
    if a == 100 and 64 <= b <= 127:
        return "tailnet"
    if a == 192 and b == 0 and c == 2:
        return None
    if a == 198 and b == 51 and c == 100:
        return None
    if a == 203 and b == 0 and c == 113:
        return None
    return "adresse"


def _ipv6_retenue(valeur: str) -> bool:
    if valeur.count(":") < 2:
        return False
    bas = valeur.lower()
    if bas.startswith("2001:db8:") or bas.startswith("2001:db8::"):
        return False
    if bas.startswith("2001:0db8:") or bas.startswith("2001:0db8::"):
        return False
    if bas in {"2001:db8", "2001:0db8"}:
        return False
    return True


def _motif_hote(valeur: str) -> str | None:
    etiquettes = valeur.split(".")
    if len(etiquettes) < 2:
        return None
    if any(_etiquette_code(item) for item in etiquettes):
        return None
    bas = [item.lower() for item in etiquettes]
    if any(item in _RESERVES for item in bas):
        return None
    if bas[-2:] == ["ts", "net"]:
        return "tailnet"
    if bas[-1] not in _SUFFIXES:
        return None
    return "hote"


def _etiquette_code(label: str) -> bool:
    if label.isupper() or label.islower():
        return False
    return any(car.isupper() for car in label[1:])


def _dans_sha40(texte: str, debut: int, fin: int) -> bool:
    for match in _SHA40.finditer(texte):
        if debut >= match.start() and fin <= match.end():
            return True
    return False


def _machine_prefix_retenue(valeur: str) -> bool:
    bas = valeur.lower()
    for prefix in ("lxc", "ct", "vps", "srv"):
        if bas.startswith(prefix):
            suffix = bas[len(prefix) :]
            return len(suffix) >= 2 and suffix.isdigit()
    return False


def _machine_retenue(valeur: str) -> bool:
    if valeur.count("-") != 1:
        return False
    tete, queue = valeur.split("-", 1)
    if not tete or not queue.isdigit() or len(queue) < 2:
        return False
    if not tete.isalnum():
        return False
    return True


def _nom_source(source: str | bytes | Path) -> str:
    if isinstance(source, Path):
        return source.name or "diff"
    return "diff"


def _illisible_seul(nom: str) -> ControleFuites:
    marque = Marque(nom, 0, "illisible")
    return ControleFuites(False, "illisible", (marque,))
