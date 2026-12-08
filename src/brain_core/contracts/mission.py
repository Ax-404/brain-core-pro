"""Contrat de qualification d'une mission et du coupe-circuit."""

from __future__ import annotations

import re
from collections.abc import Collection, Iterable
from dataclasses import dataclass
from enum import StrEnum

from brain_core.contracts.errors import InvalidContractError
from brain_core.contracts.refs import IssueRef, require_strict_bool


MISSION_GO_LABEL = "brain/mission-go"
PROPOSITION_LABEL = "brain/proposition"
STOP_LABEL = "brain/stop"
DEFAULT_AUTHORIZED_AUTHOR = "Ax-404"
OPEN_ISSUE_STATE = "open"
ACCEPTANCE_ROOT = "tests/acceptance"
_MISSION_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]*")


def acceptance_directory(mission_id: str) -> str:
    """Chemin déclaré des tests d'acceptation : ``tests/acceptance/<mission>/``.

    Ces tests viennent du brief. Ils sont écrits avant le code, par un agent
    distinct du codeur. Le contrôle du diff verrouille ce répertoire.
    """
    if not isinstance(mission_id, str) or _MISSION_ID.fullmatch(mission_id) is None:
        raise InvalidContractError("L'identifiant de mission est illisible.")
    return f"{ACCEPTANCE_ROOT}/{mission_id}/"


class MissionStatus(StrEnum):
    """Résultat de la qualification d'une issue."""

    ELIGIBLE = "eligible"
    STOPPED = "stopped"
    WAITING_PROPOSITION = "waiting_proposition"
    REJECTED = "rejected"


@dataclass(frozen=True)
class IssueSnapshot:
    """Instantané neutre d'une issue soumis au contrat de mission."""

    ref: IssueRef
    title: str
    body: str
    author: str
    state: str = OPEN_ISSUE_STATE
    labels: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if not isinstance(self.ref, IssueRef):
            raise InvalidContractError(
                "Le champ 'ref' d'une IssueSnapshot doit être un IssueRef."
            )
        if not isinstance(self.title, str):
            raise InvalidContractError("Le champ 'title' doit être une chaîne.")
        if not isinstance(self.body, str):
            raise InvalidContractError("Le champ 'body' doit être une chaîne.")
        if not isinstance(self.author, str):
            raise InvalidContractError("Le champ 'author' doit être une chaîne.")
        if not isinstance(self.state, str):
            raise InvalidContractError("Le champ 'state' doit être une chaîne.")
        if not isinstance(self.labels, tuple) or not all(
            isinstance(label, str) for label in self.labels
        ):
            raise InvalidContractError(
                "Le champ 'labels' doit être un tuple de chaînes."
            )


@dataclass(frozen=True)
class Mission:
    """Mission validée et autorisée à entrer dans la boucle."""

    issue: IssueRef
    title: str
    body: str
    author: str
    labels: tuple[str, ...]

    @property
    def acceptance_path(self) -> str:
        """Répertoire verrouillé déclaré pour cette mission."""
        return acceptance_directory(str(self.issue.number))


@dataclass(frozen=True)
class MissionDecision:
    """Décision déterministe sur l'éligibilité d'une issue comme mission."""

    status: MissionStatus
    eligible: bool
    halted: bool
    reasons: tuple[str, ...] = ()
    mission: Mission | None = None


def is_stop_active(
    labels: Iterable[str] = (),
    *,
    global_stop: bool = False,
) -> bool:
    """Indique si le coupe-circuit ``brain/stop`` est déclenché."""
    require_strict_bool(global_stop, field_name="global_stop")
    if global_stop:
        return True
    return STOP_LABEL in frozenset(labels)


def evaluate_mission(
    issue: IssueSnapshot,
    *,
    authorized_authors: Collection[str] = (DEFAULT_AUTHORIZED_AUTHOR,),
    global_stop: bool = False,
) -> MissionDecision:
    """Qualifie une issue selon les règles de la boucle.

    - ``brain/stop`` (ou ``global_stop=True``) coupe immédiatement la boucle.
    - Une mission exige une issue ouverte, un auteur autorisé (``Ax-404`` par
      défaut) et l'étiquette ``brain/mission-go``.
    - ``brain/proposition`` attend le propriétaire et n'est pas une mission.
    """
    if not isinstance(issue, IssueSnapshot):
        raise InvalidContractError(
            "Le paramètre 'issue' doit être une instance de IssueSnapshot."
        )
    require_strict_bool(global_stop, field_name="global_stop")

    label_set = frozenset(issue.labels)
    stop_reasons: list[str] = []
    if global_stop:
        stop_reasons.append("global_stop_active")
    if STOP_LABEL in label_set:
        stop_reasons.append("stop_label_present")
    if stop_reasons:
        return MissionDecision(
            status=MissionStatus.STOPPED,
            eligible=False,
            halted=True,
            reasons=tuple(stop_reasons),
            mission=None,
        )

    allowed_authors = frozenset(
        author for author in authorized_authors if isinstance(author, str) and author.strip()
    )
    rejection_reasons: list[str] = []
    if issue.state != OPEN_ISSUE_STATE:
        rejection_reasons.append("issue_not_open")
    if not issue.author.strip() or issue.author not in allowed_authors:
        rejection_reasons.append("unauthorized_author")
    if rejection_reasons:
        return MissionDecision(
            status=MissionStatus.REJECTED,
            eligible=False,
            halted=False,
            reasons=tuple(rejection_reasons),
            mission=None,
        )

    if PROPOSITION_LABEL in label_set:
        waiting_reasons = ["proposition_waiting"]
        if MISSION_GO_LABEL in label_set:
            waiting_reasons.append("conflicting_proposition_and_mission_go")
        return MissionDecision(
            status=MissionStatus.WAITING_PROPOSITION,
            eligible=False,
            halted=False,
            reasons=tuple(waiting_reasons),
            mission=None,
        )

    if MISSION_GO_LABEL not in label_set:
        return MissionDecision(
            status=MissionStatus.REJECTED,
            eligible=False,
            halted=False,
            reasons=("missing_mission_go_label",),
            mission=None,
        )

    return MissionDecision(
        status=MissionStatus.ELIGIBLE,
        eligible=True,
        halted=False,
        reasons=(),
        mission=Mission(
            issue=issue.ref,
            title=issue.title,
            body=issue.body,
            author=issue.author,
            labels=issue.labels,
        ),
    )
