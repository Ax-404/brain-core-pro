"""Lecture périodique des issues ouvertes, par le port de forge déjà présent.

Seuls ``list_issues`` et ``get_issue`` sont appelés. La qualification est
déléguée à ``evaluate_mission`` : ce module ne réécrit pas ses règles.
Le titre et le corps d'une issue sont recopiés comme données.
"""

from __future__ import annotations

import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from enum import StrEnum

from brain_core.contracts import (
    OPEN_ISSUE_STATE,
    InvalidContractError,
    IssueRef,
    IssueSnapshot,
    Mission,
    MissionDecision,
    MissionStatus,
    evaluate_mission,
)
from brain_core.forge.ports import Forge, ForgeIssue
from brain_core.lecture.errors import ForgeReadError, InvalidLectureError


DEFAULT_READ_INTERVAL = timedelta(minutes=5)
READ_FAILURE_MESSAGE = "La lecture de la forge a échoué."


class HaltCause(StrEnum):
    """Raison pour laquelle la boucle de lecture s'arrête."""

    STOP_ISSUE = "stop_issue"
    READ_ERROR = "read_error"


@dataclass(frozen=True)
class QualifiedIssue:
    """Issue ouverte lue, avec la décision du contrat de mission.

    ``title`` et ``body`` sont les textes lus, sans transformation.
    """

    ref: IssueRef
    title: str
    body: str
    author: str
    labels: tuple[str, ...]
    decision: MissionDecision
    state: str = "open"
    updated_at: datetime | None = None
    actors: tuple[tuple[str, datetime], ...] = ()

    def __post_init__(self) -> None:
        if not isinstance(self.ref, IssueRef):
            raise InvalidLectureError("Le champ 'ref' doit être un IssueRef.")
        if not isinstance(self.title, str) or not isinstance(self.body, str):
            raise InvalidLectureError("Le titre et le corps doivent être des chaînes.")
        if not isinstance(self.author, str):
            raise InvalidLectureError("Le champ 'author' doit être une chaîne.")
        if not isinstance(self.labels, tuple) or not all(
            isinstance(label, str) for label in self.labels
        ):
            raise InvalidLectureError(
                "Le champ 'labels' doit être un tuple de chaînes."
            )
        if not isinstance(self.decision, MissionDecision):
            raise InvalidLectureError(
                "Le champ 'decision' doit être une MissionDecision."
            )
        if not isinstance(self.state, str) or not self.state.strip():
            raise InvalidLectureError("Le champ 'state' doit être une chaîne non vide.")
        if self.updated_at is not None and (
            not isinstance(self.updated_at, datetime) or self.updated_at.tzinfo is None
        ):
            raise InvalidLectureError("Le champ 'updated_at' doit porter un fuseau.")
        mission = self.decision.mission
        if mission is None:
            return
        if (
            mission.title != self.title
            or mission.body != self.body
            or mission.author != self.author
            or mission.labels != self.labels
            or mission.issue != self.ref
        ):
            raise InvalidLectureError(
                "Le texte de l'issue ne peut pas être réécrit."
            )


@dataclass(frozen=True)
class CycleReading:
    """Résultat d'une lecture. Une lecture arrêtée ne contient aucune mission."""

    read_at: datetime
    halted: bool
    halt_cause: HaltCause | None
    error_type: str | None
    error_message: str | None
    qualified: tuple[QualifiedIssue, ...]
    missions: tuple[Mission, ...]
    waiting: tuple[QualifiedIssue, ...]
    refused: tuple[QualifiedIssue, ...]

    def __post_init__(self) -> None:
        _require_aware_datetime(self.read_at, field_name="read_at")
        _require_bool(self.halted, field_name="halted")
        _require_issue_tuple(self.qualified, field_name="qualified")
        _require_issue_tuple(self.waiting, field_name="waiting")
        _require_issue_tuple(self.refused, field_name="refused")
        if not isinstance(self.missions, tuple) or not all(
            isinstance(mission, Mission) for mission in self.missions
        ):
            raise InvalidLectureError(
                "Le champ 'missions' doit être un tuple de missions."
            )
        if self.halt_cause is not None and not isinstance(self.halt_cause, HaltCause):
            raise InvalidLectureError(
                "Le champ 'halt_cause' doit être une cause d'arrêt ou None."
            )
        if self.halted:
            _require_halted_cycle(self)
            return
        if (
            self.halt_cause is not None
            or self.error_type is not None
            or self.error_message is not None
        ):
            raise InvalidLectureError(
                "Une lecture en cours n'a ni cause d'arrêt ni erreur."
            )
        _require_partition(self)


@dataclass(frozen=True)
class PeriodicReadingResult:
    """Lectures successives jusqu'à l'arrêt ou jusqu'au nombre de cycles demandé."""

    interval: timedelta
    halted: bool
    halt_cause: HaltCause | None
    cycles: tuple[CycleReading, ...]

    def __post_init__(self) -> None:
        if not isinstance(self.interval, timedelta) or self.interval <= timedelta(0):
            raise InvalidLectureError(
                "L'intervalle de lecture doit être un timedelta strictement positif."
            )
        _require_bool(self.halted, field_name="halted")
        if self.halt_cause is not None and not isinstance(self.halt_cause, HaltCause):
            raise InvalidLectureError(
                "Le champ 'halt_cause' doit être une cause d'arrêt ou None."
            )
        if not isinstance(self.cycles, tuple) or not self.cycles:
            raise InvalidLectureError(
                "Le champ 'cycles' doit être un tuple non vide de lectures."
            )
        if not all(isinstance(cycle, CycleReading) for cycle in self.cycles):
            raise InvalidLectureError(
                "Le champ 'cycles' doit être un tuple non vide de lectures."
            )
        if any(cycle.halted for cycle in self.cycles[:-1]):
            raise InvalidLectureError("Une lecture arrêtée ne continue pas.")
        last = self.cycles[-1]
        if self.halted:
            if self.halt_cause is None or last.halt_cause is not self.halt_cause:
                raise InvalidLectureError(
                    "L'arrêt de la boucle doit être celui de la dernière lecture."
                )
            return
        if self.halt_cause is not None or last.halted:
            raise InvalidLectureError(
                "Une boucle non arrêtée ne porte pas de cause d'arrêt."
            )


def default_clock() -> datetime:
    """Horloge UTC utilisée lorsqu'aucune horloge n'est injectée."""
    return datetime.now(timezone.utc)


def sleep_for(duration: timedelta) -> None:
    """Attend exactement la durée injectée, jamais une autre."""
    time.sleep(_require_interval(duration).total_seconds())


def read_once(
    forge: Forge,
    *,
    repository: str,
    clock: Callable[[], datetime] | None = None,
    authorized_authors: Sequence[str] | None = None,
) -> CycleReading:
    """Lit les issues ouvertes une fois et les qualifie.

    ``get_issue`` fait foi. Une pull request n'est pas qualifiée. Une issue
    qui n'est plus ouverte n'est pas qualifiée. Le texte n'est pas interprété.
    """
    repository = _require_repository(repository)
    authors = _require_authors(authorized_authors)
    read_at = _read_clock(clock)

    try:
        listed = forge.list_issues(state=OPEN_ISSUE_STATE)
    except Exception as exc:
        return _failure(read_at, exc)

    try:
        numbers = _numbers_from_list(listed)
    except ForgeReadError:
        return _failure(read_at, ForgeReadError())

    kept: list[QualifiedIssue] = []
    for number in numbers:
        try:
            loaded = forge.get_issue(number)
        except Exception as exc:
            return _failure(read_at, exc)
        try:
            issue = _require_fresh_issue(loaded, expected_number=number)
        except ForgeReadError:
            return _failure(read_at, ForgeReadError())
        if issue.is_pull_request or issue.state != OPEN_ISSUE_STATE:
            continue
        try:
            qualified = _qualify(
                issue,
                repository=repository,
                authorized_authors=authors,
            )
        except (ForgeReadError, InvalidContractError) as exc:
            return _failure(read_at, exc)
        if qualified.decision.halted:
            return _stopped(read_at, qualified)
        kept.append(qualified)

    return _classified(read_at, tuple(kept))


def run_periodic_reading(
    forge: Forge,
    *,
    repository: str,
    interval: timedelta = DEFAULT_READ_INTERVAL,
    sleep: Callable[[timedelta], None] | None = None,
    clock: Callable[[], datetime] | None = None,
    max_cycles: int | None = None,
    authorized_authors: Sequence[str] | None = None,
) -> PeriodicReadingResult:
    """Lit, attend la durée injectée, puis relit, jusqu'à l'arrêt.

    La première lecture est immédiate. L'attente n'a lieu qu'entre deux
    lectures qui ne sont pas un arrêt. Sans ``max_cycles``, la fonction
    revient seulement lorsqu'une issue ouverte arrête la qualification ou
    lorsqu'une lecture échoue.
    """
    pause = _require_interval(interval)
    limit = _require_max_cycles(max_cycles)
    repository = _require_repository(repository)
    authors = _require_authors(authorized_authors)
    sleeper = _require_sleeper(sleep)
    if clock is not None and not callable(clock):
        raise InvalidLectureError("L'horloge doit être appelable.")

    cycles: list[CycleReading] = []
    while True:
        cycle = read_once(
            forge,
            repository=repository,
            clock=clock,
            authorized_authors=authors,
        )
        cycles.append(cycle)
        if cycle.halted or (limit is not None and len(cycles) >= limit):
            break
        sleeper(pause)

    last = cycles[-1]
    return PeriodicReadingResult(
        interval=pause,
        halted=last.halted,
        halt_cause=last.halt_cause,
        cycles=tuple(cycles),
    )


def _qualify(
    issue: ForgeIssue,
    *,
    repository: str,
    authorized_authors: Sequence[str] | None,
) -> QualifiedIssue:
    labels = _require_labels(issue.labels)
    ref = IssueRef(repository=repository, number=issue.number)
    from brain_core.contracts.mission import launch_effective_autonomy_for_snapshot

    effective = (
        launch_effective_autonomy_for_snapshot()
        if issue.mission_go_actor is not None
        else None
    )
    snapshot = IssueSnapshot(
        ref=ref,
        title=issue.title,
        body=issue.body,
        author=issue.author,
        state=issue.state,
        labels=labels,
        mission_go_actor=issue.mission_go_actor,
        effective_autonomy=effective,
    )
    if authorized_authors is None:
        decision = evaluate_mission(snapshot)
    else:
        decision = evaluate_mission(
            snapshot,
            authorized_authors=authorized_authors,
        )
    return QualifiedIssue(
        ref=ref,
        title=issue.title,
        body=issue.body,
        author=issue.author,
        labels=labels,
        decision=decision,
        state=issue.state,
        updated_at=issue.updated_at,
        actors=issue.actors,
    )


def _classified(read_at: datetime, qualified: tuple[QualifiedIssue, ...]) -> CycleReading:
    missions: list[Mission] = []
    waiting: list[QualifiedIssue] = []
    refused: list[QualifiedIssue] = []
    for item in qualified:
        status = item.decision.status
        if status is MissionStatus.ELIGIBLE:
            mission = item.decision.mission
            if not isinstance(mission, Mission):
                raise InvalidLectureError(
                    "Une issue éligible doit porter une mission."
                )
            missions.append(mission)
        elif status is MissionStatus.WAITING_PROPOSITION:
            waiting.append(item)
        elif status is MissionStatus.REJECTED:
            refused.append(item)
        else:
            raise InvalidLectureError(
                "La lecture classe chaque issue une seule fois."
            )
    return CycleReading(
        read_at=read_at,
        halted=False,
        halt_cause=None,
        error_type=None,
        error_message=None,
        qualified=qualified,
        missions=tuple(missions),
        waiting=tuple(waiting),
        refused=tuple(refused),
    )


def _stopped(read_at: datetime, item: QualifiedIssue) -> CycleReading:
    return CycleReading(
        read_at=read_at,
        halted=True,
        halt_cause=HaltCause.STOP_ISSUE,
        error_type=None,
        error_message=None,
        qualified=(item,),
        missions=(),
        waiting=(),
        refused=(),
    )


def _failure(read_at: datetime, exc: BaseException) -> CycleReading:
    return CycleReading(
        read_at=read_at,
        halted=True,
        halt_cause=HaltCause.READ_ERROR,
        error_type=type(exc).__name__,
        error_message=READ_FAILURE_MESSAGE,
        qualified=(),
        missions=(),
        waiting=(),
        refused=(),
    )


def _numbers_from_list(listed: object) -> tuple[int, ...]:
    if not isinstance(listed, list):
        raise ForgeReadError()
    numbers: list[int] = []
    seen: set[int] = set()
    for item in listed:
        issue = _require_listed_issue(item)
        if issue.number in seen:
            continue
        seen.add(issue.number)
        numbers.append(issue.number)
    return tuple(numbers)


def _require_listed_issue(value: object) -> ForgeIssue:
    if not isinstance(value, ForgeIssue) or type(value.number) is not int:
        raise ForgeReadError()
    if value.number <= 0:
        raise ForgeReadError()
    return value


def _require_fresh_issue(value: object, *, expected_number: int) -> ForgeIssue:
    issue = _require_listed_issue(value)
    if issue.number != expected_number:
        raise ForgeReadError()
    if (
        not isinstance(issue.title, str)
        or not isinstance(issue.body, str)
        or not isinstance(issue.author, str)
        or not isinstance(issue.state, str)
        or type(issue.is_pull_request) is not bool
    ):
        raise ForgeReadError()
    _require_labels(issue.labels)
    return issue


def _require_labels(labels: object) -> tuple[str, ...]:
    if isinstance(labels, (str, bytes)) or not isinstance(labels, tuple):
        raise ForgeReadError()
    if not all(isinstance(label, str) for label in labels):
        raise ForgeReadError()
    return labels


def _require_interval(interval: object) -> timedelta:
    if not isinstance(interval, timedelta) or interval <= timedelta(0):
        raise InvalidLectureError(
            "L'intervalle de lecture doit être un timedelta strictement positif."
        )
    return interval


def _require_max_cycles(max_cycles: object) -> int | None:
    if max_cycles is None:
        return None
    if type(max_cycles) is not int or max_cycles < 1:
        raise InvalidLectureError(
            "Le nombre de cycles doit être un entier supérieur ou égal à 1."
        )
    return max_cycles


def _require_repository(repository: object) -> str:
    if not isinstance(repository, str) or not repository.strip():
        raise InvalidLectureError("Le dépôt de lecture doit être une chaîne non vide.")
    return repository


def _require_authors(authors: object) -> Sequence[str] | None:
    if authors is None:
        return None
    if isinstance(authors, (str, bytes)) or not isinstance(authors, Sequence):
        raise InvalidLectureError(
            "Les auteurs autorisés doivent être une séquence de chaînes."
        )
    if not all(isinstance(author, str) for author in authors):
        raise InvalidLectureError(
            "Les auteurs autorisés doivent être une séquence de chaînes."
        )
    return authors


def _require_sleeper(sleep: object) -> Callable[[timedelta], None]:
    if sleep is None:
        return sleep_for
    if not callable(sleep):
        raise InvalidLectureError("L'attente doit être appelable.")
    return sleep


def _read_clock(clock: Callable[[], datetime] | None) -> datetime:
    if clock is None:
        clock = default_clock
    elif not callable(clock):
        raise InvalidLectureError("L'horloge doit être appelable.")
    try:
        current = clock()
    except InvalidLectureError:
        raise
    except Exception as exc:
        raise InvalidLectureError("L'horloge n'a pas pu fournir d'instant.") from exc
    return _require_aware_datetime(current, field_name="clock")


def _require_aware_datetime(value: object, *, field_name: str) -> datetime:
    if not isinstance(value, datetime):
        raise InvalidLectureError(f"Le champ {field_name!r} doit être un datetime.")
    if value.tzinfo is None or value.tzinfo.utcoffset(value) is None:
        raise InvalidLectureError(
            f"Le champ {field_name!r} doit être un datetime conscient du fuseau."
        )
    return value


def _require_bool(value: object, *, field_name: str) -> bool:
    if type(value) is not bool:
        raise InvalidLectureError(
            f"Le champ {field_name!r} doit être un booléen strict."
        )
    return value


def _require_issue_tuple(value: object, *, field_name: str) -> None:
    if not isinstance(value, tuple) or not all(
        isinstance(item, QualifiedIssue) for item in value
    ):
        raise InvalidLectureError(
            f"Le champ {field_name!r} doit être un tuple d'issues qualifiées."
        )


def _require_halted_cycle(cycle: CycleReading) -> None:
    if cycle.halt_cause is HaltCause.READ_ERROR:
        if cycle.qualified or cycle.missions or cycle.waiting or cycle.refused:
            raise InvalidLectureError(
                "Une erreur de lecture ne qualifie aucune issue."
            )
        if not isinstance(cycle.error_type, str) or not cycle.error_type.strip():
            raise InvalidLectureError("Une erreur de lecture porte son type.")
        if cycle.error_message != READ_FAILURE_MESSAGE:
            raise InvalidLectureError(
                "Une erreur de lecture ne recopie pas le texte de la forge."
            )
        return
    if cycle.halt_cause is not HaltCause.STOP_ISSUE:
        raise InvalidLectureError("Une lecture arrêtée doit nommer sa cause.")
    if cycle.error_type is not None or cycle.error_message is not None:
        raise InvalidLectureError("Un arrêt sur issue n'est pas une erreur de lecture.")
    if not cycle.qualified or not all(item.decision.halted for item in cycle.qualified):
        raise InvalidLectureError("L'arrêt doit citer l'issue qui l'a déclenché.")
    if cycle.missions or cycle.waiting or cycle.refused:
        raise InvalidLectureError("Une lecture arrêtée ne rend aucune mission.")


def _require_partition(cycle: CycleReading) -> None:
    missions: list[QualifiedIssue] = []
    waiting: list[QualifiedIssue] = []
    refused: list[QualifiedIssue] = []
    for item in cycle.qualified:
        status = item.decision.status
        if status is MissionStatus.ELIGIBLE:
            missions.append(item)
        elif status is MissionStatus.WAITING_PROPOSITION:
            waiting.append(item)
        elif status is MissionStatus.REJECTED:
            refused.append(item)
        else:
            raise InvalidLectureError("La lecture classe chaque issue une seule fois.")
    if len(missions) + len(waiting) + len(refused) != len(cycle.qualified):
        raise InvalidLectureError("La lecture classe chaque issue une seule fois.")
    expected = tuple(
        item.decision.mission for item in missions if item.decision.mission is not None
    )
    if len(expected) != len(missions) or cycle.missions != expected:
        raise InvalidLectureError(
            "Les missions doivent être exactement les issues éligibles."
        )
    if cycle.waiting != tuple(waiting) or cycle.refused != tuple(refused):
        raise InvalidLectureError("La lecture classe chaque issue une seule fois.")
