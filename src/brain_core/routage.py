"""Trace du choix de routage.

La proposition vient du routage déjà présent. Le choix peut s'en écarter
seulement avec une raison. Un choix autre que le profil ordinaire exige une
validation explicite. Le modèle du relecteur doit différer de celui de
l'auteur : ce contrôle ne se désactive pas. Une politique illisible refuse.
Aucune base n'est ouverte sans connexion. Le harnais ne démarre pas et
aucun palier ne monte.
"""

from __future__ import annotations

from dataclasses import dataclass

from brain_core.autonomy import AutonomyPolicy, InvalidAutonomyError, parse_policy
from brain_core.harnais.errors import HarnessRefusedError
from brain_core.harnais.routing import DIFFICULT_MODEL, ORDINARY_PROFILE, author_route
from brain_core.persistence import ConnectionProtocol, PostgresRepository


_KNOWN_MODELS = frozenset({ORDINARY_PROFILE, DIFFICULT_MODEL})
_GAP = "choix-different"


@dataclass(frozen=True)
class RoutingTraceDecision:
    """Trace opaque : proposition, choix, écart. accepted reste faux en cas de refus."""

    accepted: bool
    recorded: bool
    proposal: str = ""
    choice: str = ""
    gap: str = ""
    reason: str = ""
    author_model: str = ""
    reviewer_model: str = ""
    explicit_validation: bool = False

    def __post_init__(self) -> None:
        if type(self.accepted) is not bool or type(self.recorded) is not bool:
            raise InvalidAutonomyError("La trace de routage est invalide.")
        if type(self.explicit_validation) is not bool:
            raise InvalidAutonomyError("La trace de routage est invalide.")
        if self.recorded and not self.accepted:
            raise InvalidAutonomyError("Un refus n'est pas enregistré.")
        if self.accepted and (
            _same_model(self.author_model, self.reviewer_model)
            or _same_model(self.proposal, self.reviewer_model)
        ):
            raise InvalidAutonomyError("Le relecteur a le même modèle que l'auteur.")


def record_routing_trace(
    *,
    labels: tuple[str, ...],
    credit_limited: bool,
    choice: str,
    reviewer_model: str,
    policy: AutonomyPolicy | str,
    reason: str = "",
    explicit_validation: bool = False,
    connection: ConnectionProtocol | None = None,
    repository: str = "",
    issue_number: int = 0,
) -> RoutingTraceDecision:
    """Calcule la trace. Sans connexion, aucune base n'est ouverte."""
    if _read_policy(policy) is None:
        return _refused()
    if type(explicit_validation) is not bool:
        return _refused()
    try:
        proposal = author_route(labels, credit_limited=credit_limited).profile
    except HarnessRefusedError:
        return _refused()
    chosen = _token(choice)
    reviewer = _token(reviewer_model)
    if chosen not in _KNOWN_MODELS or reviewer is None:
        return _refused()
    if _same_model(reviewer, chosen) or _same_model(reviewer, proposal):
        return RoutingTraceDecision(
            accepted=False,
            recorded=False,
            proposal=proposal,
            choice=chosen,
            gap="" if chosen == proposal else _GAP,
            author_model=chosen,
            reviewer_model=reviewer,
            explicit_validation=explicit_validation,
        )
    gap = "" if chosen == proposal else _GAP
    stated_reason = reason if isinstance(reason, str) else ""
    if gap and not _text(stated_reason):
        return RoutingTraceDecision(
            accepted=False,
            recorded=False,
            proposal=proposal,
            choice=chosen,
            gap=gap,
            author_model=chosen,
            reviewer_model=reviewer,
            explicit_validation=explicit_validation,
        )
    if "://" in stated_reason:
        return _refused()
    if chosen != ORDINARY_PROFILE and not explicit_validation:
        return RoutingTraceDecision(
            accepted=False,
            recorded=False,
            proposal=proposal,
            choice=chosen,
            gap=gap,
            reason=stated_reason.strip(),
            author_model=chosen,
            reviewer_model=reviewer,
            explicit_validation=False,
        )
    decision = RoutingTraceDecision(
        accepted=True,
        recorded=False,
        proposal=proposal,
        choice=chosen,
        gap=gap,
        reason=stated_reason.strip(),
        author_model=chosen,
        reviewer_model=reviewer,
        explicit_validation=explicit_validation,
    )
    if connection is None:
        return decision
    if not _repository_ok(repository) or type(issue_number) is not int or issue_number <= 0:
        return _refused()
    PostgresRepository(connection).save_routing_trace(
        {
            "repository": repository.strip(),
            "issue_number": issue_number,
            "proposal": decision.proposal,
            "choice": decision.choice,
            "gap": decision.gap,
            "reason": decision.reason or None,
            "author_model": decision.author_model,
            "reviewer_model": decision.reviewer_model,
            "explicit_validation": decision.explicit_validation,
        }
    )
    return RoutingTraceDecision(
        accepted=True,
        recorded=True,
        proposal=decision.proposal,
        choice=decision.choice,
        gap=decision.gap,
        reason=decision.reason,
        author_model=decision.author_model,
        reviewer_model=decision.reviewer_model,
        explicit_validation=decision.explicit_validation,
    )


def _refused() -> RoutingTraceDecision:
    return RoutingTraceDecision(accepted=False, recorded=False)


def _read_policy(policy: AutonomyPolicy | str) -> AutonomyPolicy | None:
    if isinstance(policy, AutonomyPolicy):
        return policy
    if not isinstance(policy, str):
        return None
    try:
        return parse_policy(policy)
    except InvalidAutonomyError:
        return None


def _same_model(left: str, right: str) -> bool:
    return left.casefold() == right.casefold()


def _token(value: object) -> str | None:
    if not isinstance(value, str) or not value.strip() or value != value.strip():
        return None
    if any(mark in value for mark in ("://", "@", "/", "\\", " ", "\t")):
        return None
    return value


def _text(value: str) -> bool:
    return bool(value.strip()) and "://" not in value


def _repository_ok(value: object) -> bool:
    if not isinstance(value, str) or not value.strip() or "://" in value:
        return False
    return True
