"""Environnement courant d'un dépôt : staging ou prod.

Un projet est le dépôt déjà nommé ``owner/name``. La valeur demandée vient
de ``BRAIN_PROJECT_ENV``. Elle ne déclenche aucun déploiement.
"""

from __future__ import annotations

from collections.abc import Collection, Mapping
from dataclasses import dataclass
from datetime import datetime
import re
from typing import Literal, Protocol

from brain_core.cycle_journal import write_environment


ENV_VAR = "BRAIN_PROJECT_ENV"
STAGING = "staging"
PROD = "prod"
KNOWN = frozenset({STAGING, PROD})
CODES = frozenset(
    {"ci_green", "verification_ok", "cycle_summary", "migrations_listed", "recette_ok"}
)
_REASONS = frozenset(
    {"promotion", "promotion_incomplete", "rollback", "unchanged", "forbidden", "unknown"}
)
_REPO = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,80}/[A-Za-z0-9][A-Za-z0-9._-]{0,80}$")
_DECISIONS = frozenset({"accepted", "refused", "unchanged"})


class ProjectEnvError(Exception):
    """Refus d'environnement, sans recopier la valeur fournie."""


@dataclass(frozen=True)
class ProjectLine:
    """Ligne courante d'un dépôt."""

    repository: str
    environment: str
    recorded_at: datetime
    reason: str


@dataclass(frozen=True)
class ProjectDecision:
    """Décision de transition. ``deploys`` reste faux."""

    decision: str
    reason: str
    environment: str
    persist: bool
    deploys: Literal[False] = False

    def __post_init__(self) -> None:
        if self.decision not in _DECISIONS or self.reason not in _REASONS:
            raise ProjectEnvError("La décision d'environnement est illisible.")
        if self.environment not in KNOWN and self.environment != "":
            raise ProjectEnvError("La décision d'environnement est illisible.")
        if self.deploys is not False:
            raise ProjectEnvError("Le projet ne déploie pas.")


class ProjectStore(Protocol):
    """Lecture et remplacement de la ligne courante."""

    def load(self, repository: str) -> ProjectLine | None:
        """Relit la ligne du dépôt, ou rien."""

    def save(self, line: ProjectLine) -> None:
        """Remplace la ligne courante du dépôt."""


def environment_from_env(environ: Mapping[str, str]) -> str:
    """``staging`` si la variable est absente ou vide. Sinon ``staging`` ou ``prod``."""
    raw = environ.get(ENV_VAR, "")
    if not isinstance(raw, str):
        raise ProjectEnvError("L'environnement du projet est inconnu.")
    value = raw.strip()
    if value == "":
        return STAGING
    if value in KNOWN:
        return value
    raise ProjectEnvError("L'environnement du projet est inconnu.")


def decide(current: str, requested: str, codes: Collection[str]) -> ProjectDecision:
    """Choisit la transition sans écrire et sans appeler de forge."""
    if requested not in KNOWN:
        return _decision("refused", "unknown", _kept(current), False)
    if current not in KNOWN:
        return _decision("refused", "forbidden", "", False)
    if current == requested:
        return _decision("unchanged", "unchanged", current, False)
    if current == STAGING and requested == PROD:
        if CODES <= frozenset(codes):
            return _decision("accepted", "promotion", PROD, True)
        return _decision("refused", "promotion_incomplete", STAGING, False)
    if current == PROD and requested == STAGING:
        return _decision("accepted", "rollback", STAGING, True)
    return _decision("refused", "forbidden", current, False)


def apply(
    store: ProjectStore,
    repository: str,
    requested: str,
    codes: Collection[str],
    now: datetime,
) -> ProjectDecision:
    """Applique la transition. Une valeur inconnue n'ouvre pas le dépôt."""
    if requested not in KNOWN:
        decision = decide("", requested, ())
        _journal(repository, decision, now)
        return decision
    name = _repository(repository)
    current_line = store.load(name)
    current = STAGING if current_line is None else current_line.environment
    decision = decide(current, requested, codes)
    _journal(name, decision, now)
    if decision.persist:
        store.save(ProjectLine(name, decision.environment, now, decision.reason))
    return decision


def _decision(decision: str, reason: str, environment: str, persist: bool) -> ProjectDecision:
    return ProjectDecision(decision, reason, environment, persist, False)


def _kept(current: str) -> str:
    return current if current in KNOWN else ""


def _journal(repository: str, decision: ProjectDecision, now: datetime) -> None:
    write_environment(
        repository=repository,
        decision=decision.decision,
        reason=decision.reason,
        environment=decision.environment,
        read_at=now,
    )


def _repository(value: str) -> str:
    if isinstance(value, str) and _REPO.fullmatch(value) is not None:
        return value
    raise ProjectEnvError("Le dépôt du projet est illisible.")
