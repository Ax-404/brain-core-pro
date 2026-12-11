"""Garde-fou : acteur nommé, délai 21600 s, plafond 3 par jour UTC."""

from __future__ import annotations

import logging
import threading
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from brain_core.harnais.brief import controler_fiche
from brain_core.identities import SERVICE_ACTOR, is_non_human_forge_login  # noqa: F401

_LOG = logging.getLogger("brain_core.garde")
DEFAULT_MIN_INTERVAL_SECONDS = 21600
DEFAULT_DAILY_CAP = 3
MIN_ENV = "BRAIN_RELAUNCH_MIN_SECONDS"
CAP_ENV = "BRAIN_RELAUNCH_DAILY_CAP"
_UNLIMITED = frozenset(
    {"illimité", "illimite", "unlimited", "inf", "infinity", "infini"}
)


class GuardConfigError(Exception):
    pass


class GuardStoreError(Exception):
    pass


@dataclass(frozen=True)
class GuardConfig:

    min_interval_seconds: int = DEFAULT_MIN_INTERVAL_SECONDS
    daily_cap: int = DEFAULT_DAILY_CAP

    def __post_init__(self) -> None:
        _require_positive(self.min_interval_seconds)
        _require_positive(self.daily_cap)


@dataclass(frozen=True)
class IssueView:

    title: str
    body: str
    state: str
    labels: tuple[str, ...]
    updated_at: datetime | None = None
    actors: tuple[tuple[str, datetime], ...] = ()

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

    repository: str
    issue_number: int
    outcome: str
    reason: str
    recorded_at: datetime
    view: IssueView
    attempt: str


@dataclass(frozen=True)
class GuardDecision:

    outcome: str
    reason: str
    issue_number: int


@dataclass(frozen=True)
class GuardNote:

    issue_number: int
    outcome: str
    reason: str
    launches_today: int
    next_launch_at: datetime | None


@dataclass(frozen=True)
class GuardClaim:

    repository: str
    issue_number: int
    view: IssueView
    now: datetime
    attempt: str


def config_from_env(environ: Mapping[str, str]) -> GuardConfig:
    return GuardConfig(
        min_interval_seconds=_configured_int(environ.get(MIN_ENV), default=DEFAULT_MIN_INTERVAL_SECONDS),
        daily_cap=_configured_int(environ.get(CAP_ENV), default=DEFAULT_DAILY_CAP),
    )


def log_start(config: GuardConfig) -> None:
    _LOG.info(
        "event=demarrage delai_secondes=%s plafond_journalier=%s fuseau=UTC",
        config.min_interval_seconds,
        config.daily_cap,
    )


def log_config_error() -> None:
    _LOG.error("event=erreur reason=config_invalide")


def log_no_database() -> None:
    _LOG.error("event=arret reason=sans_base")


def human_event(view: IssueView, *, launched_at: datetime) -> bool:
    """Vrai si un acteur autre que le service a agi après le dernier lancement."""
    if not isinstance(launched_at, datetime) or launched_at.tzinfo is None:
        return False
    for login, acted_at in view.actors:
        if is_non_human_forge_login(login):
            continue
        if acted_at > launched_at:
            return True
    return False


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
        return _opened(claim, "premier")
    if not human_event(claim.view, launched_at=last.recorded_at):
        return _decision(claim.issue_number, "refused", "sans_evenement_humain"), True
    limit = last.recorded_at + timedelta(seconds=config.min_interval_seconds)
    if claim.now < limit:
        return _decision(claim.issue_number, "refused", "delai_non_ecoule"), True
    return _opened(claim, "evenement_humain")


def observe(
    records: tuple[GuardRecord, ...],
    claim: GuardClaim,
    config: GuardConfig,
    decision: GuardDecision,
    *,
    inserted: bool,
) -> GuardNote:
    """Compteurs lus après la décision, sans nouvelle écriture."""
    start, end = _utc_day(claim.now)
    count = sum(
        1
        for record in records
        if record.outcome == "launched" and start <= record.recorded_at < end
    )
    if inserted and decision.outcome == "launched":
        count += 1
    return GuardNote(
        issue_number=decision.issue_number,
        outcome=decision.outcome,
        reason=decision.reason,
        launches_today=count,
        next_launch_at=_next_launch(records, claim, config, decision, inserted=inserted),
    )


class _NoteBook:

    def __init__(self) -> None:
        self._items: list[GuardNote] = []
        self._taken = 0

    def add(self, note: GuardNote) -> None:
        self._items.append(note)

    def take(self) -> tuple[GuardNote, ...]:
        fresh = tuple(self._items[self._taken :])
        self._taken = len(self._items)
        return fresh


class MemoryGuard:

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
        self._notes = _NoteBook()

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
        claim = GuardClaim(
            repository=repository,
            issue_number=issue_number,
            view=view,
            now=now,
            attempt=attempt,
        )
        with self._lock:
            decision, insert = evaluate(tuple(self._records), claim, self._config)
            self._notes.add(
                observe(tuple(self._records), claim, self._config, decision, inserted=insert)
            )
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

    def take_notes(self) -> tuple[GuardNote, ...]:
        with self._lock:
            return self._notes.take()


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
        if record.issue_number != issue_number or record.outcome != "launched":
            continue
        if found is None or record.recorded_at > found.recorded_at:
            found = record
    return found


def _opened(claim: GuardClaim, reason: str) -> tuple[GuardDecision, bool]:
    if not controler_fiche(claim.view.body).accepte:
        return _decision(claim.issue_number, "refused", "brief_incomplet"), True
    return _decision(claim.issue_number, "launched", reason), True


def _decision(issue_number: int, outcome: str, reason: str) -> GuardDecision:
    return GuardDecision(outcome=outcome, reason=reason, issue_number=issue_number)


def _utc_day(moment: datetime) -> tuple[datetime, datetime]:
    utc = moment.astimezone(timezone.utc)
    start = datetime(utc.year, utc.month, utc.day, tzinfo=timezone.utc)
    return start, start + timedelta(days=1)


def _next_launch(
    records: tuple[GuardRecord, ...],
    claim: GuardClaim,
    config: GuardConfig,
    decision: GuardDecision,
    *,
    inserted: bool,
) -> datetime | None:
    if decision.reason in {"sans_base", "sans_evenement_humain"}:
        return None
    if decision.reason == "plafond_journalier":
        return _utc_day(claim.now)[1]
    if decision.outcome != "launched":
        last = _last_launch(records, claim.issue_number)
        if last is None:
            return None
        return last.recorded_at + timedelta(seconds=config.min_interval_seconds)
    if inserted:
        return claim.now + timedelta(seconds=config.min_interval_seconds)
    last = _last_launch(records, claim.issue_number)
    if last is None:
        return None
    return last.recorded_at + timedelta(seconds=config.min_interval_seconds)


class ClosedGuard:
    def __init__(self) -> None:
        self._notes = _NoteBook()

    def take_notes(self) -> tuple[GuardNote, ...]:
        return self._notes.take()

    def claim(
        self,
        *,
        repository: str,
        issue_number: int,
        view: IssueView,
        now: datetime,
        attempt: str,
    ) -> GuardDecision:
        del repository, view, now, attempt
        decision = _decision(issue_number, "stopped", "sans_base")
        self._notes.add(GuardNote(issue_number, "stopped", "sans_base", 0, None))
        _log_decision(decision)
        return decision


def _log_decision(decision: GuardDecision) -> None:
    _LOG.info(
        "event=decision outcome=%s reason=%s issue=%s",
        decision.outcome,
        decision.reason,
        decision.issue_number,
    )
