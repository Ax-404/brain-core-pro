"""Plafond de deux corrections automatiques par issue ou par demande.

Un échec de tests ou de recette compte une tentative. Au-delà, la relance
est refusée. Le port d'alerte écrit une ligne et n'ouvre aucun envoi.
"""

from __future__ import annotations

import logging
import re
import threading
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import Protocol

from brain_core.garde import SERVICE_ACTOR, GuardDecision, GuardNote


_LOG = logging.getLogger("brain_core.corrections")
CEILING = 2
REASON = "plafond_corrections"
_SOURCES = frozenset({"tests", "recette"})
_KINDS = frozenset({"issue", "pull"})
_SIGNAL_KINDS = frozenset({"comment", "change", "commit"})
_HUMAN_KINDS = frozenset({"comment", "change"})
_AGENTS = frozenset({"cursor-agent"})
_OUTCOMES = frozenset({"counted", "stopped"})
_EMAIL = re.compile(r"[^@\s]+@[^@\s]+\.[^@\s]+")
_IP = re.compile(r"\b(?:\d{1,3}\.){3}\d{1,3}\b")
_SUMMARY_LEN = 120


class CorrectionError(Exception):
    """Compteur illisible. Le message ne reprend pas la valeur fournie."""


class AlertPort(Protocol):
    """Port neutre. Une autre implémentation peut remplacer l'écriture locale."""

    def emit(self, avis: CorrectionEscalation | None = None, **champs: object) -> None:
        """Signale le plafond, sans réseau."""


@dataclass(frozen=True)
class CorrectionEscalation:
    """Escalade immuable au passage à ``stopped``."""

    reason: str
    target_kind: str
    target_number: int
    attempts: int
    source: str
    summary: str


class JournalAlert:
    """Écrit la ligne stable. Aucun envoi réseau."""

    def emit(self, avis: CorrectionEscalation | None = None, **champs: object) -> None:
        escalation = _escalation_from_emit(avis, champs)
        if escalation is None:
            _LOG.warning("event=alerte reason=plafond_corrections")
            return
        _LOG.warning("%s", _journal_escalation(escalation))


@dataclass(frozen=True)
class CorrectionSignal:
    """Acteur déjà nommé. Un commit ne remet pas le compteur à zéro."""

    kind: str
    login: str
    acted_at: datetime


@dataclass(frozen=True)
class CorrectionRequest:
    """Une tentative, identifiée pour rester idempotente."""

    kind: str
    number: int
    source: str
    attempt: str
    now: datetime
    signals: tuple[CorrectionSignal, ...] = ()


@dataclass(frozen=True)
class AttemptRecord:
    attempt: str
    source: str
    outcome: str
    recorded_at: datetime


@dataclass(frozen=True)
class CorrectionDecision:
    outcome: str
    reason: str
    attempts: int
    relaunch: bool


@dataclass(frozen=True)
class Transition:
    attempts: int
    last_at: datetime | None
    blocked: bool
    record: AttemptRecord | None
    decision: CorrectionDecision
    alert: bool
    changed: bool
    escalation: CorrectionEscalation | None = None


@dataclass(frozen=True)
class _State:
    attempts: int
    last_at: datetime | None
    blocked: bool


def target(kind: str, number: int) -> tuple[str, int]:
    """Cible déjà vérifiée : issue ou demande, numéro strictement positif."""
    return _kind(kind), _number(number)


def repository_name(value: str) -> str:
    """Nom de dépôt accepté par le compteur."""
    if not isinstance(value, str):
        raise CorrectionError("Le dépôt du compteur est illisible.")
    name = value.strip()
    if not name or len(name) > 200 or "://" in name or " " in name or "@" in name:
        raise CorrectionError("Le dépôt du compteur est illisible.")
    return name


def human_actor(login: str) -> bool:
    """Vrai si le login n'est ni le service ni une identité d'agent."""
    if not isinstance(login, str):
        return False
    folded = login.strip().casefold()
    if not folded or folded.endswith("[bot]"):
        return False
    if folded == SERVICE_ACTOR.casefold() or folded in _AGENTS:
        return False
    return True


def resets(last_at: datetime | None, signals: tuple[CorrectionSignal, ...]) -> bool:
    """Un commentaire ou un changement humain, postérieur, remet à zéro."""
    if last_at is None:
        return False
    for signal in signals:
        _signal(signal)
        if signal.kind not in _HUMAN_KINDS:
            continue
        if signal.acted_at > last_at and human_actor(signal.login):
            return True
    return False


def decide(
    state: _State,
    existing: AttemptRecord | None,
    request: CorrectionRequest,
) -> Transition:
    """Applique la remise à zéro, puis compte ou refuse."""
    _request(request)
    attempts = state.attempts
    last_at = state.last_at
    blocked = state.blocked
    changed = resets(last_at, request.signals)
    if changed:
        attempts = 0
        last_at = None
        blocked = False
    if existing is not None:
        return _replay(attempts, last_at, blocked, existing, changed)
    if attempts >= CEILING:
        if blocked:
            return _held_blocked(attempts, last_at, request)
        return _stop(attempts, request)
    return _count(attempts, request)


class _Book:
    def __init__(self) -> None:
        self._notes: list[GuardNote] = []
        self._taken = 0
        self._note_lock = threading.Lock()

    def remember(self, number: int) -> GuardDecision:
        decision = GuardDecision("refused", REASON, number)
        with self._note_lock:
            self._notes.append(GuardNote(number, "refused", REASON, 0, None))
        return decision

    def take_notes(self) -> tuple[GuardNote, ...]:
        with self._note_lock:
            fresh = tuple(self._notes[self._taken :])
            self._taken = len(self._notes)
        return fresh


class MemoryCorrectionLedger(_Book):
    """Compteur en mémoire, verrouillé, repris tel quel au redémarrage."""

    def __init__(
        self,
        repository: str,
        states: Mapping[tuple[str, int], _State] | None = None,
        seen: Mapping[tuple[str, int, str], AttemptRecord] | None = None,
        alert: AlertPort | None = None,
    ) -> None:
        super().__init__()
        self._repository = repository_name(repository)
        self._states = {} if states is None else dict(states)
        self._seen = {} if seen is None else dict(seen)
        self._alert = JournalAlert() if alert is None else alert
        self._lock = threading.Lock()

    @property
    def repository(self) -> str:
        return self._repository

    def snapshot(
        self,
    ) -> tuple[dict[tuple[str, int], _State], dict[tuple[str, int, str], AttemptRecord]]:
        with self._lock:
            return dict(self._states), dict(self._seen)

    def note(self, request: CorrectionRequest) -> CorrectionDecision:
        with self._lock:
            decision, escalation = self._note(request)
        if escalation is not None:
            self._alert.emit(escalation)
        return decision

    def observe(self, kind: str, number: int, signals: tuple[CorrectionSignal, ...]) -> None:
        with self._lock:
            self._observe(kind, number, signals)

    def refusal(self, issue_number: int) -> GuardDecision | None:
        with self._lock:
            state = self._states.get(("issue", issue_number))
            if state is None or not state.blocked:
                return None
            return self.remember(issue_number)

    def _note(self, request: CorrectionRequest) -> tuple[CorrectionDecision, CorrectionEscalation | None]:
        key = (_kind(request.kind), _number(request.number))
        state = self._states.get(key, _State(0, None, False))
        existing = self._seen.get((*key, request.attempt))
        result = decide(state, existing, request)
        self._states[key] = _State(result.attempts, result.last_at, result.blocked)
        if result.record is not None:
            self._seen[(*key, result.record.attempt)] = result.record
        escalation = result.escalation if result.alert else None
        return result.decision, escalation

    def _observe(self, kind: str, number: int, signals: tuple[CorrectionSignal, ...]) -> None:
        key = (_kind(kind), _number(number))
        state = self._states.get(key)
        if state is None or not resets(state.last_at, signals):
            return
        self._states[key] = _State(0, None, False)


def _replay(
    attempts: int,
    last_at: datetime | None,
    blocked: bool,
    existing: AttemptRecord,
    changed: bool,
) -> Transition:
    if existing.outcome not in _OUTCOMES:
        raise CorrectionError("La tentative de correction est illisible.")
    stopped = existing.outcome == "stopped"
    decision = CorrectionDecision(
        "replay",
        REASON if stopped else existing.source,
        attempts,
        not stopped,
    )
    return Transition(attempts, last_at, blocked, None, decision, False, changed, None)


def _stop(attempts: int, request: CorrectionRequest) -> Transition:
    record = AttemptRecord(request.attempt, request.source, "stopped", request.now)
    decision = CorrectionDecision("stopped", REASON, attempts, False)
    escalation = _escalation(request)
    return Transition(attempts, request.now, True, record, decision, True, True, escalation)


def _held_blocked(
    attempts: int,
    last_at: datetime | None,
    request: CorrectionRequest,
) -> Transition:
    record = AttemptRecord(request.attempt, request.source, "stopped", request.now)
    decision = CorrectionDecision("stopped", REASON, attempts, False)
    return Transition(attempts, last_at, True, record, decision, False, True, None)


def _count(attempts: int, request: CorrectionRequest) -> Transition:
    record = AttemptRecord(request.attempt, request.source, "counted", request.now)
    decision = CorrectionDecision("counted", request.source, attempts + 1, True)
    return Transition(attempts + 1, request.now, False, record, decision, False, True, None)


def _escalation(request: CorrectionRequest) -> CorrectionEscalation:
    return CorrectionEscalation(
        REASON,
        request.kind,
        request.number,
        CEILING,
        request.source,
        _sanitize_summary(request),
    )


def _escalation_from_emit(
    avis: CorrectionEscalation | None,
    champs: Mapping[str, object] | object,
) -> CorrectionEscalation | None:
    if isinstance(avis, CorrectionEscalation):
        return avis
    if not isinstance(champs, Mapping) or not champs:
        return None
    reason = champs.get("reason", REASON)
    target_kind = champs.get("target_kind")
    target_number = champs.get("target_number")
    attempts = champs.get("attempts")
    source = champs.get("source")
    summary = champs.get("summary")
    if not isinstance(reason, str):
        return None
    if target_kind not in _KINDS or not isinstance(source, str) or source not in _SOURCES:
        return None
    if type(target_number) is not int or type(attempts) is not int:
        return None
    if not isinstance(summary, str) or not summary.strip():
        return None
    return CorrectionEscalation(
        reason,
        str(target_kind),
        target_number,
        attempts,
        source,
        _journal_summary(summary),
    )


def _journal_escalation(escalation: CorrectionEscalation) -> str:
    summary = _journal_summary(escalation.summary)
    return (
        f"event=alerte reason={escalation.reason} "
        f"target_kind={escalation.target_kind} "
        f"target_number={escalation.target_number} "
        f"attempts={escalation.attempts} "
        f"source={escalation.source} "
        f"summary={summary}"
    )


def _journal_summary(text: str) -> str:
    cleaned = "".join(character for character in text if character >= " " and character not in "\r\n\t")
    cleaned = _EMAIL.sub("", cleaned)
    cleaned = _IP.sub("", cleaned)
    cleaned = cleaned.replace("://", "")
    parts = cleaned.split()
    folded = " ".join(part for part in parts if part and "@" not in part and "/" not in part).strip()
    if len(folded) > _SUMMARY_LEN:
        folded = folded[:_SUMMARY_LEN].rstrip()
    return folded


def _sanitize_summary(request: CorrectionRequest) -> str:
    folded = _journal_summary(request.attempt)
    if not folded:
        folded = f"{request.source}:{request.kind}:{request.number}"
    return folded


def _request(request: CorrectionRequest) -> None:
    if not isinstance(request, CorrectionRequest):
        raise CorrectionError("La tentative de correction est illisible.")
    _kind(request.kind)
    _number(request.number)
    if request.source not in _SOURCES:
        raise CorrectionError("La tentative de correction est illisible.")
    _attempt(request.attempt)
    _moment(request.now)
    if not isinstance(request.signals, tuple):
        raise CorrectionError("La tentative de correction est illisible.")
    for signal in request.signals:
        _signal(signal)


def _signal(signal: CorrectionSignal) -> None:
    if not isinstance(signal, CorrectionSignal) or signal.kind not in _SIGNAL_KINDS:
        raise CorrectionError("L'événement du compteur est illisible.")
    if not isinstance(signal.login, str) or not signal.login.strip():
        raise CorrectionError("L'événement du compteur est illisible.")
    if len(signal.login) > 200 or "://" in signal.login:
        raise CorrectionError("L'événement du compteur est illisible.")
    _moment(signal.acted_at)


def _kind(value: str) -> str:
    if value not in _KINDS:
        raise CorrectionError("La cible du compteur est illisible.")
    return value


def _number(value: int) -> int:
    if type(value) is not int or value <= 0:
        raise CorrectionError("La cible du compteur est illisible.")
    return value


def _attempt(value: str) -> str:
    if not isinstance(value, str):
        raise CorrectionError("La tentative de correction est illisible.")
    text = value.strip()
    if not text or len(text) > 200 or "://" in text or "\n" in text:
        raise CorrectionError("La tentative de correction est illisible.")
    return text


def _moment(value: datetime) -> datetime:
    if not isinstance(value, datetime) or value.tzinfo is None:
        raise CorrectionError("L'instant du compteur est illisible.")
    return value
