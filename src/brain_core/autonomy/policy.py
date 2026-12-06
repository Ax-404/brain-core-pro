"""Politique d'autonomie.

Le palier par défaut est A0. La fusion automatique est refusée : aucune
valeur vraie n'est acceptée, ni à la construction ni à la lecture du texte.
La lecture n'applique pas les 10 fusions ni les 3 jours : elle ne change
aucun palier.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from brain_core.autonomy.errors import InvalidAutonomyError
from brain_core.autonomy.fusion_policy import absent_fusion_request, evaluate_fusion_policy
from brain_core.autonomy.levels import DEFAULT_AUTONOMY_LEVEL, AutonomyLevel
from brain_core.autonomy.validation import require_strict_bool


_ACTION_ORDER = (
    "issue",
    "code",
    "approve",
    "merge",
    "deploy",
    "policy_change",
    "scope_change",
    "mission_launch",
)
_FLEXIBLE_ACTIONS = frozenset({"issue", "code", "approve", "merge"})
_A0_A1_OR_A2 = frozenset(
    {AutonomyLevel.A0, AutonomyLevel.A1, AutonomyLevel.A2}
)
_POLICY_KEYS = frozenset({"palier_par_defaut", "auto_merge", *_ACTION_ORDER})
_DEFAULT_ACTIONS = tuple((name, DEFAULT_AUTONOMY_LEVEL) for name in _ACTION_ORDER)


@dataclass(frozen=True)
class AutonomyPolicy:
    """Plafond écrit par la politique. Le départ, sans précision, est A0."""

    level: AutonomyLevel = DEFAULT_AUTONOMY_LEVEL
    auto_merge: bool = False
    actions: tuple[tuple[str, AutonomyLevel], ...] = _DEFAULT_ACTIONS
    automation_reasons: tuple[str, ...] = ()
    merges: Literal[False] = False

    def __post_init__(self) -> None:
        if not isinstance(self.level, AutonomyLevel):
            raise InvalidAutonomyError(
                "Le champ 'level' doit être un palier A0, A1, A2 ou A3."
            )
        require_strict_bool(self.auto_merge, field_name="auto_merge")
        if self.auto_merge is not False:
            raise InvalidAutonomyError("La fusion automatique est interdite.")
        if (
            not isinstance(self.actions, tuple)
            or len(self.actions) != len(_ACTION_ORDER)
        ):
            raise InvalidAutonomyError("Les paliers par action sont invalides.")
        for index, (name, level) in enumerate(self.actions):
            if name != _ACTION_ORDER[index] or not isinstance(level, AutonomyLevel):
                raise InvalidAutonomyError("Les paliers par action sont invalides.")
            _require_action_level(name, level)
        _require_automation(self.automation_reasons, self.merges)

    def level_for(self, action: str) -> AutonomyLevel:
        """Retourne le palier écrit pour une action connue."""
        for name, level in self.actions:
            if name == action:
                return level
        raise InvalidAutonomyError("Action de politique inconnue.")


def parse_policy(text: str) -> AutonomyPolicy:
    """Lit un texte de politique limité aux clés connues.

    Les clés absentes valent A0 et ``auto_merge: false``. Toute demande de
    fusion automatique est rejetée. ``issue``, ``code``, ``approve`` et
    ``merge`` acceptent A0, A1 ou A2. Les quatre autres actions n'acceptent
    que A0. Si ``merge`` est A2, les conditions absentes refusent
    l'automatisme. Cette lecture ne fusionne pas et n'applique aucune montée.
    """
    if not isinstance(text, str):
        raise InvalidAutonomyError("La politique doit être un texte.")

    found_level: AutonomyLevel | None = None
    found_auto_merge: bool | None = None
    found_actions: dict[str, AutonomyLevel] = {}
    seen: set[str] = set()
    for line_number, raw_line in enumerate(text.splitlines(), start=1):
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        if ":" not in line:
            raise InvalidAutonomyError(
                f"Ligne de politique invalide ({line_number})."
            )
        key, raw_value = line.split(":", 1)
        key = key.strip()
        value = raw_value.strip()
        if key not in _POLICY_KEYS:
            raise InvalidAutonomyError(
                f"Clé de politique inconnue ({line_number})."
            )
        if key in seen:
            raise InvalidAutonomyError(
                f"Clé de politique dupliquée ({line_number})."
            )
        seen.add(key)
        if key == "palier_par_defaut":
            try:
                found_level = AutonomyLevel(value)
            except ValueError as exc:
                raise InvalidAutonomyError(
                    f"Palier de politique inconnu ({line_number})."
                ) from exc
        elif key == "auto_merge":
            if value != "false":
                raise InvalidAutonomyError("La fusion automatique est interdite.")
            found_auto_merge = False
        else:
            found_actions[key] = _parse_action_value(key, value, line_number)

    actions = tuple(
        (name, found_actions.get(name, DEFAULT_AUTONOMY_LEVEL))
        for name in _ACTION_ORDER
    )
    merge_level = dict(actions)["merge"]
    reasons: tuple[str, ...] = ()
    if merge_level is AutonomyLevel.A2:
        reasons = evaluate_fusion_policy(absent_fusion_request()).reasons
    return AutonomyPolicy(
        level=DEFAULT_AUTONOMY_LEVEL if found_level is None else found_level,
        auto_merge=False if found_auto_merge is None else found_auto_merge,
        actions=actions,
        automation_reasons=reasons,
        merges=False,
    )


def _require_automation(reasons: object, merges: object) -> None:
    if merges is not False:
        raise InvalidAutonomyError("La politique ne fusionne pas.")
    if not isinstance(reasons, tuple):
        raise InvalidAutonomyError("Les motifs de fusion sont illisibles.")
    for reason in reasons:
        if not isinstance(reason, str) or reason == "":
            raise InvalidAutonomyError("Les motifs de fusion sont illisibles.")


def _parse_action_value(action: str, value: str, line_number: int) -> AutonomyLevel:
    try:
        level = AutonomyLevel(value)
    except ValueError as exc:
        raise InvalidAutonomyError(
            f"Palier de politique inconnu ({line_number})."
        ) from exc
    try:
        _require_action_level(action, level)
    except InvalidAutonomyError as exc:
        raise InvalidAutonomyError(
            f"Palier refusé pour l'action {action} ({line_number})."
        ) from exc
    return level


def _require_action_level(action: str, level: AutonomyLevel) -> None:
    if action in _FLEXIBLE_ACTIONS:
        if level not in _A0_A1_OR_A2:
            raise InvalidAutonomyError(
                "Cette action n'accepte que les paliers A0, A1 et A2."
            )
        return
    if level is not AutonomyLevel.A0:
        raise InvalidAutonomyError("Cette action n'accepte que le palier A0.")
