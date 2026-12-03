"""Garde-fou des relances.

Un lancement est l'ouverture d'une boucle, avant l'appel de l'adaptateur.
Au plus un lancement par issue tant qu'aucun événement humain n'est survenu
depuis le dernier lancement enregistré. Un événement humain est un fait déjà
visible sur l'issue lue par ``get_issue``, strictement postérieur à ce
lancement, et dont l'acteur n'est pas ce service : modification du titre ou
du corps, changement d'état (étiquette, fermeture, réouverture), ou
``updated_at`` plus récent (un commentaire, sur GitHub comme sur Gitea, fait
avancer cet instant). Ce service n'écrit ni commentaire, ni titre, ni corps,
ni état, ni étiquette : il ne peut pas être l'acteur d'un de ces faits.
Une issue qui reste simplement ouverte n'est pas un événement humain.

Le délai minimal entre deux lancements de la même issue vaut 21600 secondes
lorsque la valeur est absente. Le plafond compte les lancements d'un jour
UTC, toutes issues confondues, et vaut 3 par défaut. Zéro, une valeur
négative ou « illimité » est refusé. Il n'existe pas de drapeau pour
désactiver le plafond.
"""

from __future__ import annotations

import logging
import threading
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

_LOG = logging.getLogger("brain_core.garde")
DEFAULT_MIN_INTERVAL_SECONDS = 21600
DEFAULT_DAILY_CAP = 3
MIN_ENV = "BRAIN_RELAUNCH_MIN_SECONDS"
CAP_ENV = "BRAIN_RELAUNCH_DAILY_CAP"
_UNLIMITED = frozenset(
    {"illimité", "illimite", "unlimited", "inf", "infinity", "infini"}
)


class GuardConfigError(Exception):
    """Valeur de garde-fou refusée."""


class GuardStoreError(Exception):
    """Trace de relance illisible."""


@dataclass(frozen=True)
class GuardConfig:
    """Délai et plafond. Les deux sont des entiers strictement positifs."""

    min_interval_seconds: int = DEFAULT_MIN_INTERVAL_SECONDS
    daily_cap: int = DEFAULT_DAILY_CAP

    def __post_init__(self) -> None:
        _require_positive(self.min_interval_seconds)
        _require_positive(self.daily_cap)


@dataclass(frozen=True)
class IssueView:
    """Instantané visible par la lecture forge actuelle."""

    title: str
    body: str
    state: str
    labels: tuple[str, ...]
    updated_at: datetime | None = None

    def __post_init__(self) -> None:
        if (
            not isinstance(self.title, str)
            or not isinstance(self.body, str)
            or not isinstance(self.state, str)
            or not self.state.strip()
            or not isinstance(self.labels, tuple)
            or not all(isinstance(label, str) for label in self.labels)
        ):
            raise GuardStoreError("L'instantané d'issue est invalide.")
        if self.updated_at is not None and (
            not isinstance(self.updated_at, datetime) or self.updated_at.tzinfo is None
        ):
            raise GuardStoreError("L'instantané d'issue est invalide.")


@dataclass(frozen=True)
class GuardRecord:
    """Une décision déjà tracée."""

    repository: str
    issue_number: int
    outcome: str
    reason: str
    recorded_at: datetime
    view: IssueView
    attempt: str


@dataclass(frozen=True)
class GuardDecision:
    """Décision de ce passage. ``launched`` est le seul lancement."""

    outcome: str
    reason: str
    issue_number: int


@dataclass(frozen=True)
class GuardClaim:
    """Demande d'un passage : dépôt, issue, instantané, instant et essai."""

    repository: str
    issue_number: int
    view: IssueView
    now: datetime
    attempt: str


def config_from_env(environ: Mapping[str, str]) -> GuardConfig:
    """Lit le délai et le plafond. Une valeur absente ou vide garde le défaut."""
    return GuardConfig(
        min_interval_seconds=_configured_int(environ.get(MIN_ENV), default=DEFAULT_MIN_INTERVAL_SECONDS),
        daily_cap=_configured_int(environ.get(CAP_ENV), default=DEFAULT_DAILY_CAP),
    )


def log_start(config: GuardConfig) -> None:
    """Journal de démarrage, sans secret et sans chemin."""
    _LOG.info(
        "event=demarrage delai_secondes=%s plafond_journalier=%s fuseau=UTC",
        config.min_interval_seconds,
        config.daily_cap,
    )


def log_config_error() -> None:
    """Journal d'une configuration refusée, sans reprendre la valeur."""
    _LOG.error("event=erreur reason=config_invalide")


def human_event(previous: IssueView, current: IssueView) -> bool:
    """Vrai si la lecture actuelle montre un fait postérieur à l'instantané."""
    if (
        previous.updated_at is not None
        and current.updated_at is not None
        and current.updated_at > previous.updated_at
    ):
        return True
    return (
        previous.title != current.title
        or previous.body != current.body
        or previous.state != current.state
        or _label_key(previous.labels) != _label_key(current.labels)
    )


def evaluate(
    records: tuple[GuardRecord, ...],
    claim: GuardClaim,
    config: GuardConfig,
) -> tuple[GuardDecision, bool]:
    """Décide et dit si la décision doit être ajoutée à la trace."""
    _require_claim(claim)
    replay = _replay(records, claim.issue_number, claim.attempt)
    if replay is not None:
        return replay, False
    start, end = _utc_day(claim.now)
    launched_today = sum(
        1
        for record in records
        if record.outcome == "launched" and start <= record.recorded_at < end
    )
    if launched_today >= config.daily_cap:
        return _decision(claim.issue_number, "stopped", "plafond_journalier"), True
    last = _last_launch(records, claim.issue_number)
    if last is None:
        return _decision(claim.issue_number, "launched", "premier"), True
    if not human_event(last.view, claim.view):
        return _decision(claim.issue_number, "refused", "sans_evenement_humain"), True
    limit = last.recorded_at + timedelta(seconds=config.min_interval_seconds)
    if claim.now < limit:
        return _decision(claim.issue_number, "refused", "delai_non_ecoule"), True
    return _decision(claim.issue_number, "launched", "evenement_humain"), True


class MemoryGuard:
    """Trace en mémoire, partagée entre deux instances pour un redémarrage."""

    def __init__(
        self,
        config: GuardConfig | None = None,
        records: list[GuardRecord] | None = None,
    ) -> None:
        self._config = GuardConfig() if config is None else config
        if not isinstance(self._config, GuardConfig):
            raise GuardConfigError("Le garde-fou de relance est illisible.")
        self._records: list[GuardRecord] = [] if records is None else records
        self._lock = threading.Lock()

    @property
    def records(self) -> list[GuardRecord]:
        return self._records

    def claim(
        self,
        *,
        repository: str,
        issue_number: int,
        view: IssueView,
        now: datetime,
        attempt: str,
    ) -> GuardDecision:
        """Enregistre au plus une décision pour cet essai, sous le verrou."""
        claim = GuardClaim(
            repository=repository,
            issue_number=issue_number,
            view=view,
            now=now,
            attempt=attempt,
        )
        with self._lock:
            decision, insert = evaluate(tuple(self._records), claim, self._config)
            if insert:
                self._records.append(
                    GuardRecord(
                        repository=claim.repository,
                        issue_number=claim.issue_number,
                        outcome=decision.outcome,
                        reason=decision.reason,
                        recorded_at=claim.now,
                        view=claim.view,
                        attempt=claim.attempt,
                    )
                )
                _log_decision(decision)
            return decision


def _configured_int(raw: object, *, default: int) -> int:
    if raw is None:
        return default
    if not isinstance(raw, str):
        raise GuardConfigError("Le garde-fou de relance est illisible.")
    text = raw.strip()
    if not text:
        return default
    if text.casefold() in _UNLIMITED:
        raise GuardConfigError("Le garde-fou de relance refuse une valeur illimitée.")
    if text.startswith("-"):
        digits = text[1:]
    else:
        digits = text
    if not digits.isdigit():
        raise GuardConfigError("Le garde-fou de relance exige un entier strictement positif.")
    value = int(text)
    if value <= 0:
        raise GuardConfigError("Le garde-fou de relance exige un entier strictement positif.")
    return value


def _require_positive(value: int) -> None:
    if type(value) is not int or value <= 0:
        raise GuardConfigError("Le garde-fou de relance exige un entier strictement positif.")


def _require_claim(claim: GuardClaim) -> None:
    if (
        not isinstance(claim.repository, str)
        or not claim.repository.strip()
        or "://" in claim.repository
        or type(claim.issue_number) is not int
        or claim.issue_number <= 0
        or not isinstance(claim.now, datetime)
        or claim.now.tzinfo is None
        or not isinstance(claim.attempt, str)
        or not claim.attempt.strip()
    ):
        raise GuardStoreError("La demande de relance est invalide.")


def _replay(
    records: tuple[GuardRecord, ...],
    issue_number: int,
    attempt: str,
) -> GuardDecision | None:
    for record in records:
        if record.issue_number == issue_number and record.attempt == attempt:
            return _decision(issue_number, record.outcome, record.reason)
    return None


def _last_launch(records: tuple[GuardRecord, ...], issue_number: int) -> GuardRecord | None:
    found: GuardRecord | None = None
    for record in records:
        if record.issue_number == issue_number and record.outcome == "launched":
            found = record
    return found


def _decision(issue_number: int, outcome: str, reason: str) -> GuardDecision:
    return GuardDecision(outcome=outcome, reason=reason, issue_number=issue_number)


def _utc_day(moment: datetime) -> tuple[datetime, datetime]:
    utc = moment.astimezone(timezone.utc)
    start = datetime(utc.year, utc.month, utc.day, tzinfo=timezone.utc)
    return start, start + timedelta(days=1)


def _label_key(labels: tuple[str, ...]) -> tuple[str, ...]:
    return tuple(sorted(labels))


def _log_decision(decision: GuardDecision) -> None:
    _LOG.info(
        "event=decision outcome=%s reason=%s issue=%s",
        decision.outcome,
        decision.reason,
        decision.issue_number,
    )
