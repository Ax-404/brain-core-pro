"""Signal S4 sur les chemins de gouvernance.

Le palier effectif reste A0. Aucune fusion n'est branchée. Le prédicat
méta est celui de ``eligibilite_gouvernance`` : ``_meta_chemin`` et
``_entrees_meta``. Les workflows s'y ajoutent. Une liste vide ou
illisible fait échouer ce contrôle seulement.
"""

from __future__ import annotations

from dataclasses import dataclass

from brain_core import eligibilite_gouvernance, gouvernance_liste
from brain_core.diff_control import write_step_summary


SIGNAL = "revue d'Axel requise"
_REFUS = "refus fusion agent"
_HORS = "pas un refus de gouvernance"
_PALIER = "A0"
_ELIGIBLES = ("A2", "A3")
_WORKFLOWS = ".github/workflows"
_ABSENT = object()
_MOTIFS_ECHEC = frozenset({"illisible", "liste_vide"})


@dataclass(frozen=True)
class SignalGouvernance:
    """Décision S4. ``fusionne`` reste faux. Le palier reste A0."""

    code: int
    signal: str
    refus_fusion: bool
    motif: str
    palier: str
    eligibles: tuple[str, ...]
    fusionne: bool
    chemins: tuple[str, ...]


def controler_chemins(chemins: object, liste: object = _ABSENT) -> SignalGouvernance:
    """Classe des chemins. N'écrit rien et ne fusionne pas."""
    resolue = _resoudre_liste(liste)
    if resolue is None:
        return _echec("illisible")
    if len(resolue) == 0:
        return _echec("liste_vide")
    normaux = _normaux(chemins)
    if normaux is None:
        return _echec("illisible")
    return _classer(normaux, resolue)


def rendre(resultat: object) -> str:
    """Texte du signal, du refus, ou du motif d'échec."""
    if type(resultat) is not SignalGouvernance:
        return "illisible\n"
    if not _coherent(resultat):
        return "illisible\n"
    if resultat.code != 0:
        return resultat.motif + "\n"
    if resultat.refus_fusion:
        return _bloc((SIGNAL, _REFUS, *("  " + chemin for chemin in resultat.chemins)))
    if resultat.signal:
        return _bloc((SIGNAL, *("  " + chemin for chemin in resultat.chemins)))
    return _HORS + "\n"


def ecrire_signal(resultat: object, cible: str | None = None) -> None:
    """Écrit le signal lorsqu'il est présent. Un échec n'écrit rien."""
    if type(resultat) is not SignalGouvernance or resultat.signal != SIGNAL:
        return
    write_step_summary(rendre(resultat), cible)


def _resoudre_liste(liste: object) -> tuple[str, ...] | None:
    chargee = gouvernance_liste.load_governance_paths() if liste is _ABSENT else liste
    if type(chargee) is not tuple:
        return None
    trouves: list[str] = []
    for item in chargee:
        if type(item) is not str:
            return None
        trouves.append(item)
    return tuple(trouves)


def _normaux(chemins: object) -> tuple[str, ...] | None:
    if type(chemins) is not tuple:
        return None
    vus: list[str] = []
    for chemin in chemins:
        if type(chemin) is not str:
            return None
        normal = eligibilite_gouvernance._normaliser(chemin)
        if normal is None:
            return None
        if normal not in vus:
            vus.append(normal)
    return tuple(vus)


def _classer(chemins: tuple[str, ...], liste: tuple[str, ...]) -> SignalGouvernance:
    metas = tuple(sorted(chemin for chemin in chemins if _meta(chemin, liste)))
    if metas:
        return _decision(SIGNAL, True, _REFUS, (), metas)
    autres = tuple(
        sorted(chemin for chemin in chemins if gouvernance_liste.path_is_governance(chemin, liste) is True)
    )
    if autres:
        return _decision(SIGNAL, False, "", _ELIGIBLES, autres)
    return _decision("", False, _HORS, (), ())


def _meta(chemin: str, liste: tuple[str, ...]) -> bool:
    if eligibilite_gouvernance._meta_chemin(chemin):
        return True
    if eligibilite_gouvernance._entrees_meta(liste, (chemin,)):
        return True
    return chemin == _WORKFLOWS or chemin.startswith(_WORKFLOWS + "/")


def _decision(
    signal: str,
    refus: bool,
    motif: str,
    eligibles: tuple[str, ...],
    chemins: tuple[str, ...],
) -> SignalGouvernance:
    return SignalGouvernance(0, signal, refus, motif, _PALIER, eligibles, False, chemins)


def _echec(motif: str) -> SignalGouvernance:
    return SignalGouvernance(1, "", False, motif, _PALIER, (), False, ())


def _bloc(lignes: tuple[str, ...]) -> str:
    return "\n".join(lignes) + "\n"


def _coherent(resultat: object) -> bool:
    if type(resultat) is not SignalGouvernance or not _types(resultat):
        return False
    if resultat.palier != _PALIER or resultat.fusionne is not False:
        return False
    if resultat.code == 1:
        return _echec_coherent(resultat)
    if resultat.code != 0:
        return False
    if resultat.refus_fusion:
        return _meta_coherent(resultat)
    if resultat.signal == SIGNAL:
        return _liste_coherente(resultat)
    return _hors_coherent(resultat)


def _types(resultat: SignalGouvernance) -> bool:
    return (
        type(resultat.code) is int
        and type(resultat.signal) is str
        and type(resultat.refus_fusion) is bool
        and type(resultat.motif) is str
        and type(resultat.palier) is str
        and type(resultat.eligibles) is tuple
        and _tous_str(resultat.eligibles)
        and type(resultat.fusionne) is bool
        and type(resultat.chemins) is tuple
        and _tous_str(resultat.chemins)
    )


def _tous_str(valeurs: tuple[object, ...]) -> bool:
    for item in valeurs:
        if type(item) is not str:
            return False
    return True


def _echec_coherent(resultat: SignalGouvernance) -> bool:
    return (
        resultat.signal == ""
        and resultat.refus_fusion is False
        and resultat.motif in _MOTIFS_ECHEC
        and resultat.eligibles == ()
        and resultat.chemins == ()
    )


def _meta_coherent(resultat: SignalGouvernance) -> bool:
    return (
        resultat.signal == SIGNAL
        and resultat.motif == _REFUS
        and resultat.eligibles == ()
        and len(resultat.chemins) > 0
    )


def _liste_coherente(resultat: SignalGouvernance) -> bool:
    return (
        resultat.refus_fusion is False
        and resultat.motif == ""
        and resultat.eligibles == _ELIGIBLES
        and len(resultat.chemins) > 0
    )


def _hors_coherent(resultat: SignalGouvernance) -> bool:
    return (
        resultat.signal == ""
        and resultat.refus_fusion is False
        and resultat.motif == _HORS
        and resultat.eligibles == ()
        and resultat.chemins == ()
    )
