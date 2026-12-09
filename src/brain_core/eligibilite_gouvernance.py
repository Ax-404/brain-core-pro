"""Oracle d'éligibilité de fusion gouvernance. Pas de fusion, pas de statut posé."""

from __future__ import annotations

import re
from dataclasses import dataclass

from brain_core import ci_tete, fuites_infra, gouvernance_liste, revue_croisee
from brain_core.ci_tete import ControleTete, PreuveCi
from brain_core.fuites_infra import ControleFuites
from brain_core.revue_croisee import ControleLot

CONTEXTE = "brain-pro-ci/fusion-eligible"
VERDICT_GIT = "git-ci/verdict"

_SEGMENT = re.compile(r"^[A-Za-z0-9._+-]+$")
_HEX40 = re.compile(r"^[0-9a-f]{40}$")
_OUVERTURE = "```fichiers"
_FERMETURE = "```"
_PALIERS = frozenset({"A2", "A3"})
_CI = "scripts/ci"
_GITHUB = "forge/github.py"
_G1 = "tests/acceptance/g1_fusion_gouvernance"
_NOMS = frozenset(
    "faits-durables.md gouvernance.yml politique-autonomie.yml CODEOWNERS "
    "forge.md deploiement.md ci_tete.py fuites_infra.py fusion_ci.py "
    "revue_croisee.py diff_control.py anti_slop.py qualification.py "
    "gouvernance_liste.py eligibilite_gouvernance.py".split()
)
_S5 = frozenset("illisible invente ambigu ancetre autre_branche manquant echec attente".split())
_S6 = _S5 | frozenset(
    "quiet cle_divergente champ_auteur_manquant champ_relecteur_manquant "
    "champ_falsifie meme_modele revue_absente".split()
)
_S1 = frozenset("illisible tailnet adresse hote machine".split())
_MOTIFS = frozenset(
    "illisible fiche_non_approuvee fiche_illisible liste_vide diff_vide "
    "diff_illisible diff_hors_liste meta_gouvernance hors_gouvernance "
    "palier_refuse retard verdict_absent verdict_autre_sha verdict_refuse".split()
)
_MOTIFS = _MOTIFS | {f"ci_{nom}" for nom in _S5} | {f"revue_{nom}" for nom in _S6}
_MOTIFS = _MOTIFS | {f"fuite_{nom}" for nom in _S1}


@dataclass(frozen=True)
class VerdictGitCi:
    """Verdict git-ci déjà lu : contexte, SHA, état."""

    contexte: str
    sha: str
    etat: str


@dataclass(frozen=True)
class DossierFusion:
    """Dossier fourni par l'appelant. L'oracle ne lit ni disque, ni forge."""

    sur_main: bool
    fiche: str
    chemins: tuple[str, ...]
    diff: str
    palier: str
    tete: str
    preuve: object
    connus: tuple[object, ...]
    demande: str
    retard: int
    verdict: VerdictGitCi


@dataclass(frozen=True)
class Eligibilite:
    """Décision. ``fusionne`` reste faux : aucun merge n'est tenté."""

    accepte: bool
    motif: str
    sha: str
    fusionne: bool


def juger(dossier: object) -> Eligibilite:
    """Neuf critères, premier motif, puis arrêt. Ne pose aucun statut."""
    valide = _comme_dossier(dossier)
    if valide is None:
        return _refus("illisible")
    motif = _motifs(valide)
    if motif is not None:
        return _refus(motif)
    return Eligibilite(True, "", valide.tete, False)


def rendre(resultat: object) -> str:
    """Succès avec SHA court et long, ou refus sans SHA."""
    if type(resultat) is not Eligibilite or not _rendu_coherent(resultat):
        return "refus illisible\n"
    if not resultat.accepte:
        return f"refus {resultat.motif}\n"
    return f"{CONTEXTE} success {resultat.sha[:7]} {resultat.sha}\n"


def _refus(motif: str) -> Eligibilite:
    return Eligibilite(False, motif, "", False)


def _comme_dossier(valeur: object) -> DossierFusion | None:
    if type(valeur) is not DossierFusion:
        return None
    if not _types_texte(valeur) or not _types_suite(valeur):
        return None
    return valeur


def _types_texte(dossier: DossierFusion) -> bool:
    return (
        type(dossier.sur_main) is bool
        and type(dossier.fiche) is str
        and type(dossier.chemins) is tuple
        and _tous_str(dossier.chemins)
        and type(dossier.diff) is str
        and type(dossier.palier) is str
    )


def _types_suite(dossier: DossierFusion) -> bool:
    return (
        type(dossier.tete) is str
        and type(dossier.preuve) is PreuveCi
        and type(dossier.demande) is str
        and type(dossier.retard) is int
        and _verdict_ok(dossier.verdict)
    )


def _tous_str(chemins: tuple[object, ...]) -> bool:
    for item in chemins:
        if type(item) is not str:
            return False
    return True


def _verdict_ok(verdict: object) -> bool:
    if type(verdict) is not VerdictGitCi:
        return False
    return (
        type(verdict.contexte) is str
        and type(verdict.sha) is str
        and type(verdict.etat) is str
    )


def _motifs(dossier: DossierFusion) -> str | None:
    if dossier.sur_main is not True or dossier.fiche.strip() == "":
        return "fiche_non_approuvee"
    motif, fiche = _lire_fiche(dossier.fiche)
    if motif is not None:
        return motif
    return _apres_fiche(dossier, fiche)


def _apres_fiche(dossier: DossierFusion, fiche: tuple[str, ...]) -> str | None:
    if len(dossier.chemins) == 0:
        return "diff_vide"
    normaux = _normes(dossier.chemins)
    if normaux is None:
        return "diff_illisible"
    motif = _comparer_diff(normaux, fiche, dossier.diff)
    if motif is not None:
        return motif
    return _apres_chemins(dossier, normaux)


def _apres_chemins(dossier: DossierFusion, chemins: tuple[str, ...]) -> str | None:
    motif = _critere_meta(chemins)
    if motif is not None:
        return motif
    if dossier.palier not in _PALIERS:
        return "palier_refuse"
    return _apres_palier(dossier)


def _apres_palier(dossier: DossierFusion) -> str | None:
    motif = _critere_s5(dossier)
    if motif is not None:
        return motif
    motif = _critere_s6(dossier)
    if motif is not None:
        return motif
    if dossier.retard != 0:
        return "retard"
    return _apres_retard(dossier)


def _apres_retard(dossier: DossierFusion) -> str | None:
    motif = _critere_s1(dossier.diff)
    if motif is not None:
        return motif
    return _critere_verdict(dossier.verdict, dossier.tete)


def _lire_fiche(fiche: str) -> tuple[str | None, tuple[str, ...]]:
    lignes = fiche.splitlines()
    debut = _index_unique(lignes, _OUVERTURE)
    fin = _index_unique(lignes, _FERMETURE)
    if debut is None or fin is None or debut >= fin:
        return ("fiche_illisible", ())
    return _chemins_fiche(lignes[debut + 1 : fin])


def _index_unique(lignes: list[str], marque: str) -> int | None:
    index: int | None = None
    for numero, ligne in enumerate(lignes):
        if ligne.strip() != marque:
            continue
        if index is not None:
            return None
        index = numero
    return index


def _chemins_fiche(lignes: list[str]) -> tuple[str | None, tuple[str, ...]]:
    chemins: list[str] = []
    for ligne in lignes:
        if not ligne.strip():
            continue
        normal = _normaliser(ligne)
        if normal is None or normal in chemins:
            return ("fiche_illisible", ())
        chemins.append(normal)
    if not chemins:
        return ("liste_vide", ())
    return (None, tuple(chemins))


def _normes(chemins: tuple[str, ...]) -> tuple[str, ...] | None:
    trouvés: list[str] = []
    for chemin in chemins:
        normal = _normaliser(chemin)
        if normal is None:
            return None
        trouvés.append(normal)
    return tuple(trouvés)


def _comparer_diff(
    chemins: tuple[str, ...],
    fiche: tuple[str, ...],
    diff: str,
) -> str | None:
    cibles = _cibles(diff)
    if cibles is None or set(cibles) != set(chemins):
        return "diff_illisible"
    liste = set(fiche)
    for chemin in chemins:
        if chemin not in liste:
            return "diff_hors_liste"
    return None


def _cibles(diff: str) -> tuple[str, ...] | None:
    cibles: list[str] = []
    for ligne in diff.splitlines():
        if not ligne.startswith("diff --git "):
            continue
        mots = ligne[len("diff --git ") :].split()
        if len(mots) != 2 or not mots[1].startswith("b/"):
            return None
        normal = _normaliser(mots[1][2:])
        if normal is None:
            return None
        cibles.append(normal)
    return tuple(cibles)


def _normaliser(chemin: str) -> str | None:
    if "\x00" in chemin:
        return None
    texte = chemin.replace("\\", "/").strip()
    if texte.startswith("/"):
        return None
    parts: list[str] = []
    for part in texte.split("/"):
        if part in ("", "."):
            continue
        if part == ".." or _SEGMENT.fullmatch(part) is None:
            return None
        parts.append(part)
    if not parts:
        return None
    return "/".join(parts)


def _critere_meta(chemins: tuple[str, ...]) -> str | None:
    liste = gouvernance_liste.load_governance_paths()
    if _chemins_meta(chemins) or _entrees_meta(liste, chemins):
        return "meta_gouvernance"
    if liste is None or type(liste) is not tuple:
        return "illisible"
    if not _une_gouvernance(chemins, liste):
        return "hors_gouvernance"
    return None


def _chemins_meta(chemins: tuple[str, ...]) -> bool:
    for chemin in chemins:
        if _meta_chemin(chemin):
            return True
    return False


def _entrees_meta(liste: tuple[str, ...] | None, chemins: tuple[str, ...]) -> bool:
    if type(liste) is not tuple:
        return False
    for entree in liste:
        if type(entree) is str and _couvre(entree, chemins):
            return True
    return False


def _une_gouvernance(chemins: tuple[str, ...], liste: tuple[str, ...]) -> bool:
    for chemin in chemins:
        if gouvernance_liste.path_is_governance(chemin, liste) is True:
            return True
    return False


def _couvre(entree: str, chemins: tuple[str, ...]) -> bool:
    texte = entree.replace("\\", "/").strip()
    if not _admet(texte):
        return False
    base = _normaliser(texte)
    if base is None:
        return False
    prefixe = texte.endswith("/")
    for chemin in chemins:
        if _vise(prefixe, base, chemin):
            return True
    return False


def _admet(texte: str) -> bool:
    if _meta_chemin(texte):
        return True
    base = _normaliser(texte)
    return base is not None and _meta_chemin(base)


def _vise(prefixe: bool, base: str, chemin: str) -> bool:
    if prefixe:
        return chemin == base or chemin.startswith(base + "/")
    return chemin == base


def _meta_chemin(chemin: str) -> bool:
    parts = [part for part in chemin.split("/") if part not in ("", ".")]
    if not parts:
        return False
    if parts[-1] in _NOMS or "autonomy" in parts:
        return True
    if chemin == _CI or chemin.startswith(_CI + "/"):
        return True
    if chemin == _GITHUB or chemin.endswith("/" + _GITHUB):
        return True
    return chemin == _G1 or chemin.startswith(_G1 + "/")


def _critere_s5(dossier: DossierFusion) -> str | None:
    premier = ci_tete.controler_tete(dossier.tete, dossier.preuve, dossier.connus)
    if not _s5_ok(premier, dossier.tete):
        return _prefixe(premier, _S5, "ci_")
    second = ci_tete.rejouer_tete(_sha_preuve(dossier), dossier.tete, dossier.connus)
    if not _s5_ok(second, dossier.tete):
        return _prefixe(second, _S5, "ci_")
    return None


def _sha_preuve(dossier: DossierFusion) -> str:
    preuve = dossier.preuve
    if type(preuve) is not PreuveCi or type(preuve.sha) is not str:
        return ""
    return preuve.sha


def _s5_ok(resultat: object, tete: str) -> bool:
    return (
        type(resultat) is ControleTete
        and resultat.accepte is True
        and resultat.motif == ""
        and resultat.sha == tete
    )


def _critere_s6(dossier: DossierFusion) -> str | None:
    premier = revue_croisee.controler_lot(
        dossier.tete,
        dossier.demande,
        dossier.preuve,
        dossier.connus,
        "pull_request",
        "opened",
    )
    if not _s6_ok(premier, dossier.tete):
        return _prefixe(premier, _S6, "revue_")
    second = revue_croisee.rejouer_lot(
        _sha_preuve(dossier),
        dossier.tete,
        dossier.demande,
        dossier.connus,
        "pull_request",
        "opened",
    )
    if not _s6_ok(second, dossier.tete):
        return _prefixe(second, _S6, "revue_")
    return None


def _s6_ok(resultat: object, tete: str) -> bool:
    if type(resultat) is not ControleLot or resultat.accepte is not True:
        return False
    if resultat.motif != "ok" or resultat.sha != tete:
        return False
    return _modeles_ok(resultat.auteur, resultat.relecteur)


def _modeles_ok(auteur: object, relecteur: object) -> bool:
    if type(auteur) is not str or type(relecteur) is not str:
        return False
    if auteur == "" or relecteur == "":
        return False
    return auteur.casefold() != relecteur.casefold()


def _critere_s1(diff: str) -> str | None:
    resultat = fuites_infra.controler_diff(diff)
    if _s1_ok(resultat):
        return None
    return _prefixe(resultat, _S1, "fuite_")


def _s1_ok(resultat: object) -> bool:
    return (
        type(resultat) is ControleFuites
        and resultat.accepte is True
        and resultat.motif == ""
        and type(resultat.marques) is tuple
        and len(resultat.marques) == 0
    )


def _prefixe(resultat: object, motifs: frozenset[str], prefixe: str) -> str:
    motif = getattr(resultat, "motif", None)
    if type(motif) is str and motif in motifs:
        return prefixe + motif
    return prefixe + "illisible"


def _critere_verdict(verdict: VerdictGitCi, tete: str) -> str | None:
    if verdict.contexte != VERDICT_GIT:
        return "verdict_absent"
    if verdict.sha != tete:
        return "verdict_autre_sha"
    if verdict.etat != "success":
        return "verdict_refuse"
    return None


def _rendu_coherent(resultat: object) -> bool:
    if type(resultat) is not Eligibilite or not _rendu_types(resultat):
        return False
    if resultat.accepte:
        return resultat.motif == "" and _HEX40.fullmatch(resultat.sha) is not None
    return resultat.sha == "" and resultat.motif in _MOTIFS


def _rendu_types(resultat: Eligibilite) -> bool:
    return (
        type(resultat.accepte) is bool
        and type(resultat.motif) is str
        and type(resultat.sha) is str
        and type(resultat.fusionne) is bool
        and resultat.fusionne is False
    )
