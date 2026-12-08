"""Constat des conditions de fusion automatique.

``merge`` à A2 ne suffit pas. Une condition manquante refuse l'automatisme.
Ce module ne fusionne pas et n'appelle aucune forge.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal, Mapping


SWITCH_NAME = "BRAIN_AUTO_MERGE"
SWITCH_ON = "oui"
ACTOR = "Agent Git CI"
VERDICT_READY = "PRÊT"
VERIFICATION_SUCCESS = "success"

_FILES = frozenset(
    {
        "docs/politique-autonomie.yml",
        "src/brain_core/politique-autonomie.yml",
        "docs/faits-durables.md",
        "docs/politique.md",
        "docs/autonomie.md",
        "docs/regles-anti-slop.md",
        "docs/regles-anti-slop.yml",
        "docs/routage-runtime.yml",
        "docs/frontieres.md",
        "docs/promotion.md",
        "docs/grille-relecteur.md",
        "src/brain_core/contracts/mission.py",
        "src/brain_core/garde.py",
        "src/brain_core/forge/author.py",
        "pyproject.toml",
    }
)
_TREE = "." + "git" + "hub"
_PREFIXES = (
    "scripts/ci/",
    _TREE + "/workflows/",
    _TREE + "/rulesets/",
)
_REASONS = frozenset(
    {
        "governance_touched",
        "ci_red",
        "verification_absent",
        "branch_behind",
        "verdict_absent",
        "destructive_migration",
        "rollback_missing",
        "actor_refused",
        "switch_absent",
        "switch_refused",
        "inoperative",
    }
)


class FusionPolicyError(Exception):
    """Refus de lecture, sans recopier la valeur fournie."""


@dataclass(frozen=True)
class FusionObservations:
    """Contrôles déjà observés sur le SHA de tête. Aucun appel réseau."""

    test_green: bool
    secrets_green: bool
    verification: str
    posted_by_expected_app: bool
    up_to_date: bool
    verdict: str

    def __post_init__(self) -> None:
        _require_bool(self.test_green)
        _require_bool(self.secrets_green)
        _require_bool(self.posted_by_expected_app)
        _require_bool(self.up_to_date)
        _require_text(self.verification)
        _require_text(self.verdict)


@dataclass(frozen=True)
class FusionConstraints:
    """Acteur, interrupteur et bornes. La valeur de l'interrupteur n'est pas journalisée."""

    destructive_migration: bool
    rollback_possible: bool
    actor: str
    switch: str | None
    redeployed: bool
    status_live: bool

    def __post_init__(self) -> None:
        _require_bool(self.destructive_migration)
        _require_bool(self.rollback_possible)
        _require_bool(self.redeployed)
        _require_bool(self.status_live)
        _require_text(self.actor)
        _require_switch(self.switch)


@dataclass(frozen=True)
class FusionPolicyRequest:
    """Demande de constat. Les chemins sont des chemins de dépôt."""

    paths: tuple[str, ...]
    observations: FusionObservations
    constraints: FusionConstraints

    def __post_init__(self) -> None:
        _require_paths(self.paths)
        if not isinstance(self.observations, FusionObservations):
            raise FusionPolicyError("Les observations sont illisibles.")
        if not isinstance(self.constraints, FusionConstraints):
            raise FusionPolicyError("Les bornes sont illisibles.")


@dataclass(frozen=True)
class FusionPolicyDecision:
    """Constat. ``merges`` reste faux : les conditions réunies ne fusionnent pas."""

    reasons: tuple[str, ...]
    conditions_met: bool
    merges: Literal[False] = False

    def __post_init__(self) -> None:
        if self.merges is not False:
            raise FusionPolicyError("Cette politique ne fusionne pas.")
        _require_bool(self.conditions_met)
        if not isinstance(self.reasons, tuple):
            raise FusionPolicyError("La décision est illisible.")
        if self.conditions_met is not (self.reasons == ()):
            raise FusionPolicyError("La décision est illisible.")
        for reason in self.reasons:
            if reason not in _REASONS:
                raise FusionPolicyError("La décision est illisible.")


def switch_value(environ: Mapping[str, str]) -> str | None:
    """Valeur de ``BRAIN_AUTO_MERGE``, ou ``None`` si elle est absente."""
    if SWITCH_NAME not in environ:
        return None
    value = environ[SWITCH_NAME]
    if not isinstance(value, str):
        raise FusionPolicyError("L'interrupteur est illisible.")
    return value


def absent_fusion_request(switch: str | None = None) -> FusionPolicyRequest:
    """Constat où chaque condition manque. L'automatisme est refusé."""
    return FusionPolicyRequest(
        paths=(),
        observations=FusionObservations(
            test_green=False,
            secrets_green=False,
            verification="",
            posted_by_expected_app=False,
            up_to_date=False,
            verdict="",
        ),
        constraints=FusionConstraints(
            destructive_migration=True,
            rollback_possible=False,
            actor="",
            switch=switch,
            redeployed=False,
            status_live=False,
        ),
    )


def evaluate_fusion_policy(request: FusionPolicyRequest) -> FusionPolicyDecision:
    """Constate les conditions cumulatives. N'appelle aucune forge."""
    if not isinstance(request, FusionPolicyRequest):
        raise FusionPolicyError("La demande de politique est illisible.")
    reasons = _reasons(request)
    return FusionPolicyDecision(reasons=reasons, conditions_met=reasons == ())


def _reasons(request: FusionPolicyRequest) -> tuple[str, ...]:
    observed = request.observations
    bounds = request.constraints
    return (
        *_governance_reasons(request.paths),
        *_ci_reasons(observed.test_green, observed.secrets_green),
        *_status_reasons(observed.verification, observed.posted_by_expected_app),
        *_branch_reasons(observed.up_to_date, observed.verdict),
        *_migration_reasons(bounds.destructive_migration, bounds.rollback_possible),
        *_actor_reasons(bounds.actor, bounds.switch),
        *_live_reasons(bounds.redeployed, bounds.status_live),
    )


def _governance_reasons(paths: tuple[str, ...]) -> tuple[str, ...]:
    if any(_is_governance(path) for path in paths):
        return ("governance_touched",)
    return ()


def _ci_reasons(test_green: bool, secrets_green: bool) -> tuple[str, ...]:
    if test_green and secrets_green:
        return ()
    return ("ci_red",)


def _status_reasons(verification: str, posted: bool) -> tuple[str, ...]:
    if verification == VERIFICATION_SUCCESS and posted:
        return ()
    return ("verification_absent",)


def _branch_reasons(up_to_date: bool, verdict: str) -> tuple[str, ...]:
    found: list[str] = []
    if not up_to_date:
        found.append("branch_behind")
    if verdict != VERDICT_READY:
        found.append("verdict_absent")
    return tuple(found)


def _migration_reasons(destructive: bool, rollback: bool) -> tuple[str, ...]:
    found: list[str] = []
    if destructive:
        found.append("destructive_migration")
    if not rollback:
        found.append("rollback_missing")
    return tuple(found)


def _actor_reasons(actor: str, switch: str | None) -> tuple[str, ...]:
    found: list[str] = []
    if actor != ACTOR:
        found.append("actor_refused")
    found.extend(_switch_reasons(switch))
    return tuple(found)


def _switch_reasons(switch: str | None) -> tuple[str, ...]:
    if switch is None or switch.strip() == "":
        return ("switch_absent",)
    if switch != SWITCH_ON:
        return ("switch_refused",)
    return ()


def _live_reasons(redeployed: bool, status_live: bool) -> tuple[str, ...]:
    if redeployed and status_live:
        return ()
    return ("inoperative",)


def _is_governance(path: str) -> bool:
    normal = _normal_path(path)
    if normal in _FILES or _under_prefix(normal):
        return True
    return any("ruleset" in part for part in normal.split("/"))


def _under_prefix(normal: str) -> bool:
    for prefix in _PREFIXES:
        directory = prefix.rstrip("/")
        if normal == directory or normal.startswith(prefix):
            return True
    return False


def _normal_path(path: str) -> str:
    parts: list[str] = []
    for part in path.replace("\\", "/").strip().split("/"):
        piece = part.strip()
        if piece in ("", "."):
            continue
        if piece == "..":
            if parts:
                parts.pop()
            continue
        parts.append(piece)
    return "/".join(parts)


def _require_paths(paths: object) -> None:
    if not isinstance(paths, tuple):
        raise FusionPolicyError("Les chemins sont illisibles.")
    for path in paths:
        if not isinstance(path, str) or path.strip() == "" or "\x00" in path:
            raise FusionPolicyError("Les chemins sont illisibles.")


def _require_bool(value: object) -> None:
    if type(value) is not bool:
        raise FusionPolicyError("Un drapeau de politique est illisible.")


def _require_text(value: object) -> None:
    if not isinstance(value, str):
        raise FusionPolicyError("Un texte de politique est illisible.")


def _require_switch(value: object) -> None:
    if value is not None and not isinstance(value, str):
        raise FusionPolicyError("L'interrupteur est illisible.")
