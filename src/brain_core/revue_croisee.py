"""Contrôle L3 : modèles distincts, revue déclarée, liée au SHA de tête."""

from __future__ import annotations

import os
import re
import sys
import unicodedata
from dataclasses import dataclass

from brain_core.ci_tete import (
    CommitConnu,
    JobCi,
    PreuveCi,
    controler_tete,
    rejouer_tete,
)

QUIET_MARK = "l3: rien a verifier"
OK_MARK = "l3: modeles distincts"

_AUTHOR_KEY = "auteur-modele"
_REVIEWER_KEY = "relecteur-modele"
_REVUE_KEY = "revue"
_REVUE_OK = "presente"
_KEYS = frozenset({_AUTHOR_KEY, _REVIEWER_KEY, _REVUE_KEY})

_REASON_QUIET = "quiet"
_REASON_OK = "ok"
_REASON_MISSING_AUTHOR = "champ_auteur_manquant"
_REASON_MISSING_REVIEWER = "champ_relecteur_manquant"
_REASON_SAME = "meme_modele"
_REASON_FALSIFIED = "champ_falsifie"
_REASON_REVUE_ABSENTE = "revue_absente"
_REASON_DIVERGENTE = "cle_divergente"

_HEX40 = re.compile(r"^[0-9a-f]{40}$")
_REFUS_MOTIFS = frozenset(
    {
        "illisible",
        "invente",
        "ambigu",
        "ancetre",
        "autre_branche",
        "manquant",
        "echec",
        "attente",
        _REASON_DIVERGENTE,
        _REASON_MISSING_AUTHOR,
        _REASON_MISSING_REVIEWER,
        _REASON_FALSIFIED,
        _REASON_SAME,
        _REASON_REVUE_ABSENTE,
    }
)


@dataclass(frozen=True)
class RevueReport:
    """Résultat du contrôle L3. ok faux bloque le job ``test``."""

    ok: bool
    reason: str
    author_model: str = ""
    reviewer_model: str = ""

    def __post_init__(self) -> None:
        if type(self.ok) is not bool:
            raise ValueError("Le rapport L3 est invalide.")
        if not isinstance(self.reason, str) or self.reason.strip() == "":
            raise ValueError("Le rapport L3 est invalide.")


@dataclass(frozen=True)
class ControleLot:
    """Résultat du lot L3 lié au SHA : acceptation, motif, tête et modèles."""

    accepte: bool
    motif: str
    sha: str
    auteur: str
    relecteur: str


def parse_declaration(text: str) -> dict[str, str]:
    """Lit les clés ``auteur-modele``, ``relecteur-modele`` et ``revue``."""
    fields, _divergent = _parse_fields(text)
    return fields


def evaluate(demande: str, *, event: str = "") -> RevueReport:
    """Évalue la déclaration. Hors pull_request sans texte : sortie calme."""
    body = demande if isinstance(demande, str) else ""
    kind = event if isinstance(event, str) else ""
    if kind.casefold() != "pull_request" and body.strip() == "":
        return RevueReport(ok=True, reason=_REASON_QUIET)
    fields, divergent = _parse_fields(body)
    if divergent:
        return RevueReport(ok=False, reason=_REASON_DIVERGENTE)
    author_raw = fields.get(_AUTHOR_KEY)
    reviewer_raw = fields.get(_REVIEWER_KEY)
    revue_raw = fields.get(_REVUE_KEY)
    if author_raw is None or author_raw == "":
        return RevueReport(ok=False, reason=_REASON_MISSING_AUTHOR)
    if reviewer_raw is None or reviewer_raw == "":
        return RevueReport(ok=False, reason=_REASON_MISSING_REVIEWER)
    author = _token(author_raw)
    reviewer = _token(reviewer_raw)
    if author is None or reviewer is None:
        return RevueReport(ok=False, reason=_REASON_FALSIFIED)
    if _same_model(author, reviewer):
        return RevueReport(
            ok=False,
            reason=_REASON_SAME,
            author_model=author,
            reviewer_model=reviewer,
        )
    if revue_raw is None or revue_raw.casefold() != _REVUE_OK:
        return RevueReport(
            ok=False,
            reason=_REASON_REVUE_ABSENTE,
            author_model=author,
            reviewer_model=reviewer,
        )
    return RevueReport(
        ok=True,
        reason=_REASON_OK,
        author_model=author,
        reviewer_model=reviewer,
    )


def controler_lot(
    tete: object,
    demande: object,
    preuve: object,
    connus: object,
    event: object = "",
    action: object = "",
) -> ControleLot:
    """Contrôle SHA de tête puis déclaration L3 sur ``pull_request``."""
    del action
    canal, body = _canal(event, demande)
    if not canal:
        if body.strip() == "":
            return ControleLot(True, _REASON_QUIET, "", "", "")
        return _depuis_rapport(evaluate(body, event=""), sha="")
    tete_ctrl = controler_tete(tete, preuve, connus)
    if not tete_ctrl.accepte:
        return ControleLot(False, tete_ctrl.motif, "", "", "")
    return _depuis_rapport(evaluate(body, event="pull_request"), sha=tete_ctrl.sha)


def rejouer_lot(
    declare: object,
    tete: object,
    demande: object,
    connus: object,
    event: object = "",
    action: object = "",
) -> ControleLot:
    """Rejoue le lien SHA puis la déclaration, sans regarder les jobs."""
    del action
    canal, body = _canal(event, demande)
    if not canal:
        if body.strip() == "":
            return ControleLot(True, _REASON_QUIET, "", "", "")
        return _depuis_rapport(evaluate(body, event=""), sha="")
    tete_ctrl = rejouer_tete(declare, tete, connus)
    if not tete_ctrl.accepte:
        return ControleLot(False, tete_ctrl.motif, "", "", "")
    return _depuis_rapport(evaluate(body, event="pull_request"), sha=tete_ctrl.sha)


def render(report: RevueReport) -> str:
    """Texte court pour la CI et la synthèse d'étape."""
    if report.reason == _REASON_QUIET:
        return QUIET_MARK + "\n"
    if report.ok:
        return (
            f"{OK_MARK}\n"
            f"auteur-modele: {report.author_model}\n"
            f"relecteur-modele: {report.reviewer_model}\n"
        )
    return f"l3: refus ({report.reason})\n"


def rendre_lot(resultat: object) -> str:
    """Rapport texte du lot : succès avec modèles et SHA, ou refus."""
    if type(resultat) is not ControleLot:
        return "l3: refus (illisible)\n"
    if type(resultat.accepte) is not bool or type(resultat.motif) is not str:
        return "l3: refus (illisible)\n"
    if type(resultat.sha) is not str:
        return "l3: refus (illisible)\n"
    if type(resultat.auteur) is not str or type(resultat.relecteur) is not str:
        return "l3: refus (illisible)\n"
    if resultat.accepte:
        if resultat.motif == _REASON_QUIET:
            if resultat.sha or resultat.auteur or resultat.relecteur:
                return "l3: refus (illisible)\n"
            return QUIET_MARK + "\n"
        if resultat.motif != _REASON_OK:
            return "l3: refus (illisible)\n"
        if resultat.auteur == "" or resultat.relecteur == "":
            return "l3: refus (illisible)\n"
        text = (
            f"{OK_MARK}\n"
            f"auteur-modele: {resultat.auteur}\n"
            f"relecteur-modele: {resultat.relecteur}\n"
        )
        if resultat.sha == "":
            return text
        if not _HEX40.fullmatch(resultat.sha):
            return "l3: refus (illisible)\n"
        return text + f"{resultat.sha[:7]} {resultat.sha}\n"
    if resultat.sha or resultat.auteur or resultat.relecteur:
        return "l3: refus (illisible)\n"
    if resultat.motif not in _REFUS_MOTIFS:
        return "l3: refus (illisible)\n"
    return f"l3: refus ({resultat.motif})\n"


def main(argv: list[str] | None = None) -> int:
    """Point d'entrée CI. Lit le corps de PR, l'événement et la tête."""
    args = list(sys.argv[1:] if argv is None else argv)
    demande = _option(args, "--demande")
    if demande is None:
        demande = os.environ.get("L3_REVUE_DEMANDE", "")
    event = _option(args, "--event")
    if event is None:
        event = os.environ.get("L3_REVUE_EVENT", "")
    action = _option(args, "--action")
    if action is None:
        action = os.environ.get("L3_REVUE_ACTION", "")
    tete_flag = _has_option(args, "--tete")
    tete = _option(args, "--tete")
    if tete is None and "L3_REVUE_TETE" in os.environ:
        tete = os.environ.get("L3_REVUE_TETE", "")
        tete_flag = True
    if not tete_flag:
        report = evaluate(demande, event=event)
        text = render(report)
        sys.stdout.write(text)
        _write_step_summary(text)
        return 0 if report.ok else 1
    if tete is None:
        tete = ""
    preuve_sha = _option(args, "--preuve")
    if preuve_sha is None:
        preuve_sha = os.environ.get("L3_REVUE_PREUVE", tete)
    synthese = not _canal_env_sans_preuve(args)
    job_nom, job_statut, job_conclusion = _jobs_declares(args, synthese=synthese)
    connus = _lire_connus(args, tete, racine=synthese)
    preuve = PreuveCi(
        sha=preuve_sha,
        jobs=(JobCi(nom=job_nom, statut=job_statut, conclusion=job_conclusion),),
    )
    lot = controler_lot(tete, demande, preuve, connus, event, action)
    text = rendre_lot(lot)
    sys.stdout.write(text)
    _write_step_summary(text)
    return 0 if lot.accepte else 1


def _canal(event: object, demande: object) -> tuple[bool, str]:
    kind = event if isinstance(event, str) else ""
    body = demande if isinstance(demande, str) else ""
    return kind.casefold() == "pull_request", body


def _depuis_rapport(report: RevueReport, *, sha: str) -> ControleLot:
    if report.reason == _REASON_QUIET:
        return ControleLot(True, _REASON_QUIET, "", "", "")
    if report.ok:
        return ControleLot(True, _REASON_OK, sha, report.author_model, report.reviewer_model)
    return ControleLot(False, report.reason, "", "", "")


def _parse_fields(text: object) -> tuple[dict[str, str], bool]:
    if not isinstance(text, str):
        return {}, False
    found: dict[str, str] = {}
    divergent = False
    for raw in text.splitlines():
        line = raw.strip()
        if line == "" or ":" not in line:
            continue
        key, _, value = line.partition(":")
        name = _normalize_key(key)
        if name not in _KEYS:
            continue
        cleaned = _normalize_value(value)
        if name in found:
            if found[name].casefold() != cleaned.casefold():
                divergent = True
            continue
        found[name] = cleaned
    return found, divergent


def _normalize_key(value: str) -> str:
    return unicodedata.normalize("NFKC", value).strip().casefold()


def _normalize_value(value: str) -> str:
    return unicodedata.normalize("NFKC", value).strip()


def _token(value: str) -> str | None:
    if value == "":
        return None
    if any(mark in value for mark in ("://", "@", "/", "\\", " ", "\t")):
        return None
    return value


def _same_model(left: str, right: str) -> bool:
    return left.casefold() == right.casefold()


def mapper_resultat_job(resultat: object, *, nom: str = "test") -> tuple[str, str, str]:
    """Mappe ``needs.<job>.result`` vers ``(nom, statut, conclusion)``.

    ``success`` / ``failure`` / ``cancelled`` / ``skipped`` deviennent un job
    ``completed`` avec la même conclusion. Tout autre résultat (y compris une
    valeur non texte) reste ``in_progress`` à conclusion vide : fail-closed.
    """
    libelle = nom if isinstance(nom, str) else "test"
    if not isinstance(resultat, str):
        return (libelle, "in_progress", "")
    if resultat == "success":
        return (libelle, "completed", "success")
    if resultat == "failure":
        return (libelle, "completed", "failure")
    if resultat == "cancelled":
        return (libelle, "completed", "cancelled")
    if resultat == "skipped":
        return (libelle, "completed", "skipped")
    return (libelle, "in_progress", "")


def _canal_env_sans_preuve(args: list[str]) -> bool:
    """Canal ``L3_REVUE_TETE`` sans drapeau ``--tete`` ni preuve explicite."""
    if _has_option(args, "--tete") or "L3_REVUE_TETE" not in os.environ:
        return False
    if _has_option(args, "--preuve") or "L3_REVUE_PREUVE" in os.environ:
        return False
    return True


def _champ_job(args: list[str], drapeau: str, variable: str, defaut: str) -> str:
    """Drapeau, puis variable si elle est posée, puis défaut du canal."""
    valeur = _option(args, drapeau)
    if valeur is not None:
        return valeur
    if variable in os.environ:
        return os.environ.get(variable, "")
    return defaut


def _jobs_declares(args: list[str], *, synthese: bool) -> tuple[str, str, str]:
    """Triplet du job. Sans synthèse, une variable absente reste vide."""
    defauts = ("test", "completed", "success") if synthese else ("", "", "")
    return (
        _champ_job(args, "--job-nom", "L3_REVUE_JOB_NOM", defauts[0]),
        _champ_job(args, "--job-statut", "L3_REVUE_JOB_STATUT", defauts[1]),
        _champ_job(args, "--job-conclusion", "L3_REVUE_JOB_CONCLUSION", defauts[2]),
    )


def _lire_connus(args: list[str], tete: str, *, racine: bool) -> tuple[CommitConnu, ...]:
    declares = _options(args, "--connu")
    if declares:
        return tuple(_parse_connu_flag(item) for item in declares)
    if "L3_REVUE_CONNUS" in os.environ:
        return _parse_connus_env(os.environ.get("L3_REVUE_CONNUS", ""))
    if racine and _HEX40.fullmatch(tete):
        return (CommitConnu(tete, ()),)
    return ()


def _parse_connu_flag(raw: str) -> CommitConnu:
    if ":" in raw:
        sha, _, parents_raw = raw.partition(":")
        parents = tuple(part for part in parents_raw.split(",") if part != "")
        return CommitConnu(sha, parents)
    return CommitConnu(raw, ())


def _parse_connus_env(raw: str) -> tuple[CommitConnu, ...]:
    items: list[CommitConnu] = []
    for line in raw.splitlines():
        parts = line.split()
        if not parts:
            continue
        items.append(CommitConnu(parts[0], tuple(parts[1:])))
    return tuple(items)


def _option(args: list[str], name: str) -> str | None:
    prefix = name + "="
    for index, item in enumerate(args):
        if item == name and index + 1 < len(args):
            return args[index + 1]
        if item.startswith(prefix):
            return item[len(prefix) :]
    return None


def _options(args: list[str], name: str) -> list[str]:
    prefix = name + "="
    found: list[str] = []
    index = 0
    while index < len(args):
        item = args[index]
        if item == name and index + 1 < len(args):
            found.append(args[index + 1])
            index += 2
            continue
        if item.startswith(prefix):
            found.append(item[len(prefix) :])
        index += 1
    return found


def _has_option(args: list[str], name: str) -> bool:
    prefix = name + "="
    for index, item in enumerate(args):
        if item == name:
            return True
        if item.startswith(prefix):
            return True
    return False


def _write_step_summary(text: str) -> None:
    raw = os.environ.get("GITHUB_STEP_SUMMARY", "")
    if raw.strip() == "":
        return
    path_text = raw
    if ".." in path_text.split("/"):
        return
    try:
        with open(path_text, "a", encoding="utf-8") as handle:
            handle.write(text)
    except OSError:
        return


if __name__ == "__main__":
    raise SystemExit(main())
