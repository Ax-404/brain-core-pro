"""Contrôle d'une preuve CI sur la tête exacte (oracle sans forge)."""

from __future__ import annotations

import re
from dataclasses import dataclass

_HEX40 = re.compile(r"^[0-9a-f]{40}$")
_HEX = re.compile(r"^[0-9a-f]+$")
_MOTIFS = frozenset(
    {
        "illisible",
        "invente",
        "ambigu",
        "ancetre",
        "autre_branche",
        "manquant",
        "echec",
        "attente",
    }
)
_ECHECS = frozenset(
    {
        "failure",
        "timed_out",
        "cancelled",
        "canceled",
        "action_required",
        "stale",
        "startup_failure",
        "error",
    }
)


@dataclass(frozen=True)
class JobCi:
    """Job CI : nom, statut et conclusion."""

    nom: str
    statut: str
    conclusion: str | None


@dataclass(frozen=True)
class CommitConnu:
    """Commit connu : SHA et parents (jamais les enfants)."""

    sha: str
    parents: tuple[str, ...]


@dataclass(frozen=True)
class PreuveCi:
    """Preuve CI : SHA déclaré et jobs associés."""

    sha: str
    jobs: tuple[JobCi, ...]


@dataclass(frozen=True)
class ControleTete:
    """Résultat : acceptation, motif unique, SHA de tête ou vide."""

    accepte: bool
    motif: str
    sha: str


def controler_tete(tete: object, preuve: object, connus: object) -> ControleTete:
    """Contrôle preuve + lien vers la tête, puis issue du job ``test``."""
    index = _index_connus(tete, connus)
    if index is None or not _preuve_ok(preuve) or type(preuve) is not PreuveCi:
        return _refus("illisible")
    if type(tete) is not str or tete not in index:
        return _refus("invente")
    motif, resolu = _resoudre(preuve.sha, index)
    if motif is not None:
        return _refus(motif)
    if resolu != tete:
        return _refus("ancetre" if _ancetre(resolu, tete, index) else "autre_branche")
    return _jobs_tete(tete, preuve.jobs)


def rejouer_tete(declare: object, tete: object, connus: object) -> ControleTete:
    """Rejoue forme, identité et lien, sans regarder les jobs."""
    if type(declare) is not str:
        return _refus("illisible")
    index = _index_connus(tete, connus)
    if index is None:
        return _refus("illisible")
    if type(tete) is not str or tete not in index:
        return _refus("invente")
    motif, resolu = _resoudre(declare, index)
    if motif is not None:
        return _refus(motif)
    if resolu != tete:
        return _refus("ancetre" if _ancetre(resolu, tete, index) else "autre_branche")
    return ControleTete(True, "", tete)


def rendre(resultat: object) -> str:
    """Rapport texte : succès avec court+long, ou refus sans SHA."""
    if type(resultat) is not ControleTete:
        return "refus illisible\n"
    if type(resultat.accepte) is not bool or type(resultat.motif) is not str:
        return "refus illisible\n"
    if type(resultat.sha) is not str:
        return "refus illisible\n"
    if resultat.accepte:
        if resultat.motif or not _HEX40.fullmatch(resultat.sha):
            return "refus illisible\n"
        return f"test success {resultat.sha[:7]} {resultat.sha}\n"
    if resultat.sha or resultat.motif not in _MOTIFS:
        return "refus illisible\n"
    return f"refus {resultat.motif}\n"


def _refus(motif: str) -> ControleTete:
    return ControleTete(False, motif, "")


def _index_connus(tete: object, connus: object) -> dict[str, CommitConnu] | None:
    if type(tete) is not str or not _HEX40.fullmatch(tete):
        return None
    if type(connus) is not tuple:
        return None
    index: dict[str, CommitConnu] = {}
    for item in connus:
        if type(item) is not CommitConnu:
            return None
        if type(item.sha) is not str or not _HEX40.fullmatch(item.sha):
            return None
        if item.sha in index:
            return None
        if type(item.parents) is not tuple:
            return None
        vus: set[str] = set()
        for parent in item.parents:
            if type(parent) is not str or not _HEX40.fullmatch(parent):
                return None
            if parent == item.sha or parent in vus:
                return None
            vus.add(parent)
        index[item.sha] = item
    return index


def _preuve_ok(preuve: object) -> bool:
    if type(preuve) is not PreuveCi or type(preuve.sha) is not str:
        return False
    if type(preuve.jobs) is not tuple:
        return False
    for job in preuve.jobs:
        if type(job) is not JobCi:
            return False
        if type(job.nom) is not str or type(job.statut) is not str:
            return False
        if job.conclusion is not None and type(job.conclusion) is not str:
            return False
    return True


def _resoudre(declare: str, index: dict[str, CommitConnu]) -> tuple[str | None, str]:
    """``(motif, "")`` en refus, ou ``(None, sha)`` si résolu."""
    if not declare or len(declare) > 40 or not _HEX.fullmatch(declare):
        return ("invente", "")
    if len(declare) == 40:
        return (None, declare) if declare in index else ("invente", "")
    candidats = [sha for sha in index if sha.startswith(declare)]
    if len(declare) <= 6:
        return ("ambigu" if candidats else "invente", "")
    if not candidats:
        return ("invente", "")
    if len(candidats) > 1:
        return ("ambigu", "")
    return (None, candidats[0])


def _ancetre(cible: str, tete: str, index: dict[str, CommitConnu]) -> bool:
    vus = {tete}
    pile = list(index[tete].parents)
    while pile:
        sha = pile.pop()
        if sha in vus:
            continue
        if sha == cible:
            return True
        vus.add(sha)
        commit = index.get(sha)
        if commit is not None:
            pile.extend(commit.parents)
    return False


def _jobs_tete(tete: str, jobs: tuple[JobCi, ...]) -> ControleTete:
    tests = [job for job in jobs if job.nom == "test"]
    if not tests:
        return _refus("manquant")
    if any(job.conclusion in _ECHECS for job in tests):
        return _refus("echec")
    if any(job.statut != "completed" or job.conclusion != "success" for job in tests):
        return _refus("attente")
    return ControleTete(True, "", tete)
