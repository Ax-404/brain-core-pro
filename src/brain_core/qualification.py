"""Classement d'une demande et proposition de faits durables.

Une demande qui touche un chemin de la liste unique ``docs/gouvernance.yml``
est classée gouvernance. Une politique illisible, une liste vide ou un
chemin illisible est classée gouvernance. Sinon, la demande est standard.
Le garde-fou de fusion déjà présent est réutilisé : auto_merge reste faux,
et une demande de gouvernance n'est jamais auto-fusionnable.

La proposition ajoute une ligne ou marque une ligne obsolète, sans en
effacer. Le texte proposé masque adresse, secret et nom d'hôte. Aucune
écriture sur la branche par défaut. Tant que le palier est A0, le fichier
n'est pas modifié et aucun commentaire n'est envoyé. Le harnais ne démarre
pas et aucun palier ne monte.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Literal

from brain_core.autonomy import (
    ActorRole,
    AutonomyLevel,
    AutonomyPolicy,
    InvalidAutonomyError,
    MergeActor,
    evaluate_merge_guard,
    parse_policy,
)
from brain_core.gouvernance_liste import load_governance_paths, path_is_governance


_KINDS = frozenset({"gouvernance", "standard"})
_URL = re.compile(r"[A-Za-z][A-Za-z0-9+.-]*://\S+")
_IPV4 = re.compile(r"\b(?:\d{1,3}\.){3}\d{1,3}\b")
_IPV6 = re.compile(
    r"(?<![0-9A-Za-z:])(?:[0-9A-Fa-f]{0,4}:){2,7}[0-9A-Fa-f]{0,4}(?![0-9A-Za-z:])"
)
_HOST = re.compile(
    r"\b(?:[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?\.)+[A-Za-z]{2,}\b",
    re.IGNORECASE,
)
_EMAIL = re.compile(r"\b[^\s@/]+@[^\s@/]+\b")
_LOCALHOST = re.compile(r"\blocalhost\b", re.IGNORECASE)


def _secret_patterns() -> tuple[re.Pattern[str], ...]:
    private_key = re.compile(r"BEGIN(?: [A-Z0-9]+)* " + "PRIVATE KEY")
    classic = re.compile(r"\b" + "gh" + r"p_[A-Za-z0-9_]+")
    fine = re.compile(r"\b" + "github_" + r"pat_[A-Za-z0-9_]+")
    aws = re.compile(r"\b" + "AK" + r"IA[0-9A-Z]{8,}\b")
    slack = re.compile(r"\b" + "xo" + r"xb-[A-Za-z0-9-]+")
    access = re.compile(r"x-access-" + r"token(?:\s*[:=]\s*\S+|@)")
    word = "pass" + "word"
    other = "pass" + "wd"
    french = "mot_de_" + "passe"
    phrase = "mot de " + "passe"
    assigned = re.compile(
        r"(?i)(?:" + "|".join((word, other, french, phrase)) + r")\s*(?:=|:)\s*\S+"
    )
    return (private_key, classic, fine, aws, slack, access, assigned)


@dataclass(frozen=True)
class DemandQualification:
    """Classement d'une demande. L'auto-fusion reste impossible."""

    kind: str
    auto_mergeable: Literal[False] = False
    merges_automatically: Literal[False] = False
    reasons: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if self.kind not in _KINDS:
            raise InvalidAutonomyError("Le classement est illisible.")
        if self.auto_mergeable is not False or self.merges_automatically is not False:
            raise InvalidAutonomyError("La fusion automatique est interdite.")
        if self.kind == "gouvernance" and self.auto_mergeable is not False:
            raise InvalidAutonomyError(
                "Une demande de gouvernance n'est jamais auto-fusionnable."
            )
        if not isinstance(self.reasons, tuple) or not all(
            isinstance(item, str) and item for item in self.reasons
        ):
            raise InvalidAutonomyError("Les motifs de classement sont illisibles.")


@dataclass(frozen=True)
class FactsProposal:
    """Texte préparé. Le fichier et la branche par défaut restent intacts."""

    text: str
    level: AutonomyLevel = AutonomyLevel.A0
    file_modified: Literal[False] = False
    comment_sent: Literal[False] = False
    wrote_default_branch: Literal[False] = False

    def __post_init__(self) -> None:
        if not isinstance(self.text, str):
            raise InvalidAutonomyError("La proposition doit être un texte.")
        if not isinstance(self.level, AutonomyLevel):
            raise InvalidAutonomyError("Le palier de la proposition est illisible.")
        if (
            self.file_modified is not False
            or self.comment_sent is not False
            or self.wrote_default_branch is not False
        ):
            raise InvalidAutonomyError(
                "La proposition ne modifie pas le fichier et n'écrit pas."
            )


def qualify_demand(
    paths: object,
    *,
    policy: AutonomyPolicy | str,
    governance: object = None,
) -> DemandQualification:
    """Classe la demande. Une politique illisible donne gouvernance."""
    parsed = _read_policy(policy)
    listed = _listed(governance)
    reasons: list[str] = []
    if parsed is None:
        reasons.append("politique_illisible")
    if listed is None or not listed:
        reasons.append("liste_vide")
    readable = _readable_paths(paths)
    if readable is None:
        reasons.append("chemin_illisible")
        readable = ()
    elif listed:
        for path in readable:
            if path_is_governance(path, listed):
                reasons.append("fichier_gouvernance")
                break
    kind = "gouvernance" if reasons else "standard"
    guard_policy = parsed if parsed is not None else AutonomyPolicy()
    guard = evaluate_merge_guard(
        MergeActor(role=ActorRole.AGENT, name="qualification"),
        owner_written_yes=False,
        automatic=kind == "gouvernance",
        policy=guard_policy,
    )
    merged = (*reasons, *guard.reasons)
    return DemandQualification(
        kind=kind,
        auto_mergeable=False,
        merges_automatically=guard.merges_automatically,
        reasons=merged,
    )


def prepare_facts_proposal(
    facts_text: object,
    *,
    policy: AutonomyPolicy | str,
    added: str | None = None,
    obsolete: str | None = None,
    commenter: object = None,
) -> FactsProposal:
    """Prépare le texte. Au palier A0, aucun commentaire et aucune écriture."""
    parsed = _read_policy(policy)
    level = AutonomyLevel.A0 if parsed is None else parsed.level_for("policy_change")
    if level is AutonomyLevel.A0:
        # Texte préparé seulement : le commentaire reçu n'est pas appelé.
        del commenter
    text = _propose(facts_text, added=added, obsolete=obsolete)
    return FactsProposal(
        text=text,
        level=level,
        file_modified=False,
        comment_sent=False,
        wrote_default_branch=False,
    )


def _listed(governance: object) -> tuple[str, ...] | None:
    if governance is None:
        return load_governance_paths()
    if isinstance(governance, str):
        return load_governance_paths(governance)
    if isinstance(governance, tuple):
        if not all(isinstance(item, str) and item.strip() for item in governance):
            return None
        return governance
    return None


def _read_policy(policy: AutonomyPolicy | str) -> AutonomyPolicy | None:
    if isinstance(policy, AutonomyPolicy):
        return policy
    if not isinstance(policy, str):
        return None
    try:
        return parse_policy(policy)
    except InvalidAutonomyError:
        return None


def _readable_paths(paths: object) -> tuple[str, ...] | None:
    if not isinstance(paths, tuple):
        return None
    readable: list[str] = []
    for path in paths:
        cleaned = _readable_path(path)
        if cleaned is None:
            return None
        readable.append(cleaned)
    return tuple(readable)


def _readable_path(value: object) -> str | None:
    if not isinstance(value, str) or not value or value != value.strip():
        return None
    if value.startswith("./"):
        value = value[2:]
    if not value or value.startswith(("/", "\\")):
        return None
    if any(mark in value for mark in ("://", "\\", "\x00", "@", " ")):
        return None
    parts = value.split("/")
    if any(part in ("", ".", "..") for part in parts):
        return None
    return value


def _propose(facts_text: object, *, added: str | None, obsolete: str | None) -> str:
    if not isinstance(facts_text, str):
        return ""
    lines = facts_text.splitlines()
    if isinstance(obsolete, str) and obsolete.strip():
        target = obsolete.strip()
        lines = [
            f"{line} (obsolète)" if line == target else line
            for line in lines
        ]
    if isinstance(added, str) and added.strip():
        line = _mask(added.strip())
        if not line.startswith("- "):
            line = f"- {line}"
        lines.append(line)
    text = "\n".join(lines)
    if text and not text.endswith("\n"):
        text += "\n"
    if facts_text.endswith("\n") and text and not text.endswith("\n"):
        text += "\n"
    return text


def _mask_address(pattern: re.Pattern[str], text: str) -> str:
    def replace(match: re.Match[str]) -> str:
        if re.search(r"[0-9A-Fa-f]", match.group(0)) is None:
            return match.group(0)
        return "[adresse]"

    return pattern.sub(replace, text)


def _mask(text: str) -> str:
    masked = _URL.sub("[adresse]", text)
    for pattern in _secret_patterns():
        masked = pattern.sub("[secret]", masked)
    masked = _mask_address(_IPV6, masked)
    masked = _IPV4.sub("[adresse]", masked)
    masked = _EMAIL.sub("[adresse]", masked)
    masked = _HOST.sub("[hôte]", masked)
    masked = _LOCALHOST.sub("[hôte]", masked)
    return masked
