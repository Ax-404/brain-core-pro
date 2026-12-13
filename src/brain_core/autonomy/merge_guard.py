"""Garde-fou de fusion.

Aucun agent ne fusionne. La fusion automatique est refusée. Ce module
ne fusionne rien : il rend seulement une décision.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from typing import Literal

from brain_core.autonomy.errors import InvalidAutonomyError
from brain_core.autonomy.fusion_policy import (
    FusionPolicyRequest,
    absent_fusion_request,
    evaluate_fusion_policy,
)
from brain_core.autonomy.levels import AutonomyLevel
from brain_core.autonomy.policy import AutonomyPolicy, decide_tier
from brain_core.autonomy.validation import (
    require_non_empty_str,
    require_reason_tuple,
    require_strict_bool,
)


class ActorRole(StrEnum):
    """Rôle examiné par le garde-fou de fusion."""

    AGENT = "agent"
    OWNER = "owner"


@dataclass(frozen=True)
class MergeActor:
    """Acteur candidat à une fusion. Seul le rôle est décisif."""

    role: ActorRole
    name: str

    def __post_init__(self) -> None:
        if not isinstance(self.role, ActorRole):
            raise InvalidAutonomyError("Le champ 'role' doit être un ActorRole.")
        require_non_empty_str(self.name, field_name="name")


@dataclass(frozen=True)
class MergeGuardDecision:
    """Décision du garde-fou. Le refus est la valeur par défaut.

    ``agent_may_merge`` et ``merges_automatically`` valent toujours faux :
    aucun agent ne fusionne, et rien ne fusionne tout seul.
    """

    allowed: bool = False
    agent_may_merge: Literal[False] = False
    merges_automatically: Literal[False] = False
    reasons: tuple[str, ...] = ()
    merge_permitted: bool = False

    def __post_init__(self) -> None:
        require_strict_bool(self.allowed, field_name="allowed")
        if self.agent_may_merge is not False:
            raise InvalidAutonomyError("Aucun agent ne fusionne.")
        if self.merges_automatically is not False:
            raise InvalidAutonomyError("La fusion automatique est interdite.")
        require_strict_bool(self.merge_permitted, field_name="merge_permitted")
        require_reason_tuple(self.reasons)
        if self.allowed and self.reasons:
            raise InvalidAutonomyError(
                "Une décision autorisée ne peut pas porter de motifs de refus."
            )


def evaluate_merge_guard(
    actor: MergeActor,
    *,
    owner_written_yes: bool = False,
    automatic: bool = False,
    policy: AutonomyPolicy | None = None,
    fusion: FusionPolicyRequest | None = None,
    paths: tuple[str, ...] = (),
) -> MergeGuardDecision:
    """Évalue si une fusion est compatible avec le garde-fou.

    Un agent est toujours refusé, même s'il présente un oui écrit. Une
    demande automatique est toujours refusée. La fonction ne fusionne pas.
    """
    if not isinstance(actor, MergeActor):
        raise InvalidAutonomyError("L'acteur doit être une instance de MergeActor.")
    require_strict_bool(owner_written_yes, field_name="owner_written_yes")
    require_strict_bool(automatic, field_name="automatic")
    if policy is None:
        policy = AutonomyPolicy()
    elif not isinstance(policy, AutonomyPolicy):
        raise InvalidAutonomyError(
            "La politique doit être une instance d'AutonomyPolicy."
        )
    if policy.auto_merge is not False:
        raise InvalidAutonomyError("La fusion automatique est interdite.")

    reasons: list[str] = []
    if automatic:
        reasons.append("automatic_merge_forbidden")
    reasons.extend(_automatic_bounds(policy, automatic, fusion))
    if actor.role is ActorRole.AGENT:
        reasons.append("agent_cannot_merge")
    elif not owner_written_yes:
        reasons.append("owner_written_yes_missing")
    tier = decide_tier(policy, paths, owner_written_yes=owner_written_yes)
    for reason in tier.reasons:
        if reason not in reasons:
            reasons.append(reason)

    return MergeGuardDecision(
        allowed=len(reasons) == 0,
        agent_may_merge=False,
        merges_automatically=False,
        reasons=tuple(reasons),
        merge_permitted=tier.merge_permitted,
    )


def _automatic_bounds(
    policy: AutonomyPolicy,
    automatic: bool,
    fusion: FusionPolicyRequest | None,
) -> tuple[str, ...]:
    """Refuse l'automatisme A2 si une condition manque. Ne fusionne pas."""
    if policy.level_for("merge") is not AutonomyLevel.A2:
        return ()
    checked = evaluate_fusion_policy(
        fusion if fusion is not None else absent_fusion_request()
    )
    if checked.merges is not False:
        raise InvalidAutonomyError("Le garde-fou ne fusionne pas.")
    if not automatic or checked.conditions_met:
        return ()
    return checked.reasons
