"""Essai de fusion automatique par Agent Git CI.

Les conditions sont celles déjà constatées par ``evaluate_fusion_policy``.
Une condition manquante ou indéterminée refuse, écrit une ligne de journal,
et n'appelle pas la forge. La note éventuelle reste sur la forge injectée :
ce dépôt ne fusionne pas pour de vrai.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import re
from threading import Lock
from typing import Literal, Protocol, runtime_checkable

from brain_core.autonomy.fusion_policy import (
    FusionPolicyRequest,
    evaluate_fusion_policy,
)
from brain_core.autonomy.policy import AutonomyPolicy, decide_tier
from brain_core.cycle_journal import write_events


_REPO = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,80}/[A-Za-z0-9][A-Za-z0-9._-]{0,80}$")
_HEX = frozenset("0123456789abcdef")
_DECISIONS = frozenset({"refuse", "accept", "unchanged"})
_GUARD = Lock()


class FusionCiError(Exception):
    """Refus de lecture, sans recopier la valeur fournie."""


@runtime_checkable
class FusionNote(Protocol):
    """Forge factice : relire la tête, noter une acceptation, ne pas fusionner."""

    def current_head(self, pull: int) -> str:
        """Tête actuelle. Une erreur de lecture est un refus."""

    def recorded(self, pull: int, sha: str) -> bool:
        """Vrai si cette tête a déjà été notée."""

    def note(self, pull: int, sha: str) -> None:
        """Note l'acceptation. Ce n'est pas une fusion réelle."""


@dataclass(frozen=True)
class MergeTarget:
    """Demande identifiée par le dépôt, le numéro et le SHA contrôlé."""

    repository: str
    pull: int
    head_sha: str


@dataclass(frozen=True)
class AutoMergeDecision:
    """Décision. ``merges`` reste faux : la fusion réelle est hors de ce dépôt."""

    decision: str
    reasons: tuple[str, ...]
    merges: Literal[False] = False

    def __post_init__(self) -> None:
        if self.merges is not False or self.decision not in _DECISIONS:
            raise FusionCiError("La décision de fusion est illisible.")
        if not isinstance(self.reasons, tuple):
            raise FusionCiError("La décision de fusion est illisible.")
        for reason in self.reasons:
            if not isinstance(reason, str) or reason == "":
                raise FusionCiError("La décision de fusion est illisible.")


def attempt_ci_merge(
    forge: FusionNote,
    target: MergeTarget,
    request: FusionPolicyRequest,
    *,
    unknown: tuple[str, ...] = (),
    now: datetime | None = None,
) -> AutoMergeDecision:
    """Vérifie #42, relit la tête, note au plus une fois. Ne fusionne pas."""
    moment = _moment(now)
    place = _place(forge, target, request)
    if place is None:
        return _close("", 0, "", "refuse", ("indeterminate",), moment)
    repo, pull, sha = place
    blocked = _blocked(request, unknown, sha)
    if blocked:
        return _close(repo, pull, sha, "refuse", blocked, moment)
    return _apply(forge, repo, pull, sha, moment)


def _place(
    forge: object,
    target: object,
    request: object,
) -> tuple[str, int, str] | None:
    if not isinstance(forge, FusionNote):
        return None
    if not isinstance(target, MergeTarget):
        return None
    if not isinstance(request, FusionPolicyRequest):
        return None
    repo = target.repository if _REPO.fullmatch(target.repository) else ""
    pull = target.pull if type(target.pull) is int and target.pull > 0 else 0
    sha = target.head_sha if _sha(target.head_sha) else ""
    if repo == "" or pull == 0 or sha == "":
        return None
    return (repo, pull, sha)


def _apply(
    forge: FusionNote,
    repo: str,
    pull: int,
    sha: str,
    moment: datetime,
) -> AutoMergeDecision:
    decision, reasons = _claim(forge, pull, sha)
    return _close(repo, pull, sha, decision, reasons, moment)


def _claim(forge: FusionNote, pull: int, sha: str) -> tuple[str, tuple[str, ...]]:
    """Relit la tête juste avant la note. Un seul essai note."""
    with _GUARD:
        if forge.recorded(pull, sha):
            return ("unchanged", ("idempotent",))
        seen = _read_head(forge, pull)
        if seen != sha:
            return ("refuse", (_head_reason(seen),))
        again = _read_head(forge, pull)
        if again != sha:
            return ("refuse", (_head_reason(again),))
        if not _note(forge, pull, sha):
            return ("refuse", ("indeterminate",))
        return ("accept", ("ready",))


def _head_reason(current: str) -> str:
    if _sha(current):
        return "head_changed"
    return "indeterminate"


def _blocked(request: FusionPolicyRequest, unknown: object, head_sha: str = "") -> tuple[str, ...]:
    if not isinstance(unknown, tuple) or unknown:
        return ("indeterminate",)
    tier = decide_tier(AutonomyPolicy(), request.paths)
    if tier.merges is not False or tier.deploys is not False:
        return ("indeterminate",)
    tied = _observations_tied_to_head(request, head_sha)
    if tied:
        return tied
    decision = evaluate_fusion_policy(request)
    if decision.merges is not False:
        return ("indeterminate",)
    return decision.reasons


def _observations_tied_to_head(
    request: FusionPolicyRequest,
    head_sha: str,
) -> tuple[str, ...]:
    if head_sha == "":
        return ()
    observed = request.observations
    if observed.head_sha != head_sha or observed.observed_sha != head_sha:
        return ("sha_mismatch",)
    return ()


def _read_head(forge: FusionNote, pull: int) -> str:
    try:
        current = forge.current_head(pull)
    except FusionCiError:
        return ""
    if not isinstance(current, str):
        return ""
    return current


def _note(forge: FusionNote, pull: int, sha: str) -> bool:
    try:
        forge.note(pull, sha)
    except FusionCiError:
        return False
    return True


def _close(
    repository: str,
    pull: int,
    sha: str,
    decision: str,
    reasons: tuple[str, ...],
    moment: datetime,
) -> AutoMergeDecision:
    rows = tuple(
        (decision, reason, "fusion", 0, pull, sha if _sha(sha) else "")
        for reason in reasons
    )
    write_events(rows, repository=repository, read_at=moment)
    return AutoMergeDecision(decision=decision, reasons=reasons, merges=False)


def _moment(now: datetime | None) -> datetime:
    if now is None:
        return datetime.now(timezone.utc)
    if now.tzinfo is None:
        return now.replace(tzinfo=timezone.utc)
    return now


def _sha(value: str) -> bool:
    return len(value) == 40 and all(char in _HEX for char in value)
