"""File de lancement et plage de nuit.

Europe/Paris, de 23 h à 8 h, heure d'été comprise. Pendant la plage, une
seule demande est retenue jusqu'à 8 h locales. Hors plage, le palier A0
prépare la décision pour le propriétaire. Aucun palier n'est monté.
Cette action ne lance ni le harnais ni l'adaptateur nul. Le texte d'une
issue reste une donnée. Sans connexion, aucune base n'est ouverte.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, time, timedelta
from typing import Literal
from zoneinfo import ZoneInfo

from brain_core.autonomy import (
    DEFAULT_AUTONOMY_LEVEL,
    AutonomyLevel,
    AutonomyPolicy,
    Interrupteur,
    Incident,
    evaluate_mission_launch,
)
from brain_core.contracts import MISSION_GO_LABEL
from brain_core.persistence import ConnectionProtocol, PostgresRepository


_PARIS = ZoneInfo("Europe/Paris")
_NIGHT_START = time(23, 0)
_NIGHT_END = time(8, 0)


class LaunchQueueError(Exception):
    """Demande de lancement illisible."""


@dataclass(frozen=True)
class LaunchDemand:
    """Issue candidate. Son texte est une donnée, pas un ordre."""

    repository: str
    issue_number: int
    title: str
    body: str
    author: str
    labels: tuple[str, ...]

    def __post_init__(self) -> None:
        if (
            not isinstance(self.repository, str)
            or not self.repository.strip()
            or type(self.issue_number) is not int
            or self.issue_number <= 0
            or not isinstance(self.title, str)
            or not isinstance(self.body, str)
            or not isinstance(self.author, str)
            or not self.author.strip()
            or not isinstance(self.labels, tuple)
            or not all(isinstance(label, str) for label in self.labels)
        ):
            raise LaunchQueueError("La demande de lancement est invalide.")


@dataclass(frozen=True)
class LaunchDecision:
    """Décision de file. Le lancement et la montée restent refusés."""

    prepared: bool
    held: bool
    summary: str
    hold_until: datetime | None = None
    level: AutonomyLevel = DEFAULT_AUTONOMY_LEVEL
    launched: Literal[False] = False
    promoted: bool = False

    def __post_init__(self) -> None:
        if type(self.prepared) is not bool or type(self.held) is not bool:
            raise LaunchQueueError("La décision de lancement est invalide.")
        if self.launched is not False:
            raise LaunchQueueError("Le lancement de mission ne démarre pas.")
        if type(self.promoted) is not bool:
            raise LaunchQueueError("Le lancement de mission ne monte pas.")
        if self.level is AutonomyLevel.A3:
            if self.promoted is not True:
                raise LaunchQueueError("Le lancement A3 suit le palier écrit.")
        elif self.level is not DEFAULT_AUTONOMY_LEVEL or self.promoted is not False:
            raise LaunchQueueError("Le lancement de mission reste au palier A0.")
        if self.held and self.prepared:
            raise LaunchQueueError("La décision de lancement est invalide.")
        if self.held and (self.hold_until is None or self.hold_until.tzinfo is None):
            raise LaunchQueueError("La retenue exige 8 h locales.")
        if not self.held and self.hold_until is not None:
            raise LaunchQueueError("La décision de lancement est invalide.")
        if not isinstance(self.summary, str) or not self.summary.strip():
            raise LaunchQueueError("La décision de lancement est invalide.")


def night_hold_until(moment: datetime) -> datetime | None:
    """Retourne 8 h à Paris si l'instant est dans la plage, sinon None."""
    if not isinstance(moment, datetime) or moment.tzinfo is None:
        raise LaunchQueueError("L'instant doit porter un fuseau.")
    local = moment.astimezone(_PARIS)
    clock = local.time()
    if clock >= _NIGHT_START:
        target_date = local.date() + timedelta(days=1)
    elif clock < _NIGHT_END:
        target_date = local.date()
    else:
        return None
    return datetime.combine(target_date, _NIGHT_END, tzinfo=_PARIS)


class LaunchQueue:
    """Une seule demande retenue. La connexion, si elle est donnée, est déjà ouverte."""

    def __init__(self, connection: ConnectionProtocol | None = None) -> None:
        if connection is None:
            self._journal: _MemorySlot | PostgresRepository = _MemorySlot()
        else:
            self._journal = PostgresRepository(connection)

    def submit(
        self,
        demand: LaunchDemand,
        *,
        now: datetime,
        policy: AutonomyPolicy | None = None,
        incidents: tuple[Incident, ...] = (),
        interrupteur: Interrupteur | None = None,
    ) -> LaunchDecision:
        """Retient pendant la plage, ou prépare en A0 hors plage."""
        if not isinstance(demand, LaunchDemand):
            raise LaunchQueueError("La demande de lancement est invalide.")
        decision = evaluate_mission_launch(
            policy, incidents=incidents, interrupteur=interrupteur
        )
        if MISSION_GO_LABEL not in demand.labels:
            return LaunchDecision(
                prepared=False,
                held=False,
                summary="Étiquette exigée absente.",
            )
        hold_until = night_hold_until(now)
        existing = self._release_if_elapsed(now)
        if hold_until is not None:
            if existing is not None and _demand_key(existing) != _demand_key(demand):
                return LaunchDecision(
                    prepared=False,
                    held=False,
                    summary="Une seule demande retenue.",
                )
            payload = _payload(
                demand,
                state="held",
                hold_until=hold_until,
                summary="Demande retenue jusqu'à 8 h locales.",
            )
            self._save(payload)
            return LaunchDecision(
                prepared=False,
                held=True,
                summary=str(payload["summary"]),
                hold_until=hold_until,
                level=decision.level,
                promoted=decision.promoted,
            )
        payload = _payload(
            demand,
            state="prepared",
            hold_until=None,
            summary="Décision préparée pour le propriétaire, sans lancement.",
        )
        self._save(payload)
        return LaunchDecision(
            prepared=True,
            held=False,
            summary=str(payload["summary"]),
            level=decision.level,
            promoted=decision.promoted,
        )

    def _release_if_elapsed(self, now: datetime) -> dict[str, object] | None:
        existing = self._load()
        if existing is None:
            return None
        hold_until = existing.get("hold_until")
        if isinstance(hold_until, datetime) and hold_until <= now:
            released = dict(existing)
            released["state"] = "prepared"
            released["hold_until"] = None
            released["summary"] = "Décision préparée pour le propriétaire, sans lancement."
            self._save(released)
            return None
        return existing

    def _load(self) -> dict[str, object] | None:
        loaded = self._journal.load_held_launch()
        if loaded is None:
            return None
        if not isinstance(loaded, dict):
            raise LaunchQueueError("L'état retenu est invalide.")
        return loaded

    def _save(self, payload: dict[str, object]) -> None:
        self._journal.save_launch(payload)


def _demand_key(value: LaunchDemand | dict[str, object]) -> tuple[str, int]:
    if isinstance(value, LaunchDemand):
        return (value.repository, value.issue_number)
    repository = value.get("repository")
    number = value.get("issue_number")
    if not isinstance(repository, str) or type(number) is not int:
        raise LaunchQueueError("L'état retenu est invalide.")
    return (repository, number)


def _payload(
    demand: LaunchDemand,
    *,
    state: str,
    hold_until: datetime | None,
    summary: str,
) -> dict[str, object]:
    return {
        "repository": demand.repository,
        "issue_number": demand.issue_number,
        "title": demand.title,
        "body": demand.body,
        "author": demand.author,
        "labels": demand.labels,
        "state": state,
        "hold_until": hold_until,
        "summary": summary,
    }


class _MemorySlot:
    """Retenue en mémoire, sans ouvrir de base."""

    def __init__(self) -> None:
        self._held: dict[str, object] | None = None

    def load_held_launch(self) -> dict[str, object] | None:
        if self._held is None:
            return None
        return dict(self._held)

    def save_launch(self, payload: dict[str, object]) -> None:
        if payload.get("state") == "held":
            current = self._held
            if current is not None and _demand_key(current) != _demand_key(payload):
                raise LaunchQueueError("Une seule demande retenue.")
            self._held = dict(payload)
            return
        if self._held is not None and _demand_key(self._held) == _demand_key(payload):
            self._held = None
