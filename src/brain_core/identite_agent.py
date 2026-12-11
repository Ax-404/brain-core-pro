"""Contrôle de l'identité auteur et committer sur la plage du lot.

Le login attendu est le littéral du dépôt, le même que ``SERVICE_ACTOR``.
Aucune lecture réseau.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from brain_core.identities import SERVICE_ACTOR


LOGIN_LOT = "brain-pro-dev-bot[bot]"
_SEP = "\x1f"
_IDENTITE = re.compile(r"([^<>]+) <([^<>\s]+)>")
_MOTIFS = frozenset({"illisible", "ecart", "login"})


@dataclass(frozen=True)
class Identite:
    """Nom et courriel d'un auteur ou d'un committer."""

    nom: str
    courriel: str


@dataclass(frozen=True)
class ControleIdentite:
    """Résultat : acceptation et motif stable, ou motif vide."""

    accepte: bool
    motif: str


def parser_identite(texte: object) -> Identite | None:
    """Parse ``nom <courriel>``. ``None`` si la forme est refusée."""
    if not isinstance(texte, str):
        return None
    match = _IDENTITE.fullmatch(texte)
    if match is None:
        return None
    return Identite(match.group(1), match.group(2))


def controler_plage(texte: object) -> ControleIdentite:
    """Contrôle les lignes d'une plage. Le premier motif non vide gagne."""
    if not isinstance(texte, str) or texte == "":
        return _refus("illisible")
    lignes = texte.splitlines()
    if not lignes:
        return _refus("illisible")
    for ligne in lignes:
        motif = _ligne(ligne)
        if motif:
            return _refus(motif)
    return ControleIdentite(True, "")


def rendre(resultat: ControleIdentite) -> str:
    """Rapport ``motif`` puis un saut de ligne, sans nom ni courriel."""
    if type(resultat) is not ControleIdentite:
        return "illisible\n"
    if resultat.accepte:
        return ""
    if resultat.motif not in _MOTIFS:
        return "illisible\n"
    return resultat.motif + "\n"


def _refus(motif: str) -> ControleIdentite:
    return ControleIdentite(False, motif)


def _ligne(ligne: str) -> str:
    gauche, sep, droite = ligne.partition(_SEP)
    if sep == "" or _SEP in droite or droite == "":
        return "illisible"
    auteur = parser_identite(gauche)
    committer = parser_identite(droite)
    if auteur is None or committer is None:
        return "illisible"
    if auteur != committer:
        return "ecart"
    if LOGIN_LOT != SERVICE_ACTOR or auteur.nom != LOGIN_LOT:
        return "login"
    return ""
