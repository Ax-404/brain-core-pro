"""Politique d'autonomie.

Le palier par défaut est A0. La fusion automatique est refusée : aucune
valeur vraie n'est acceptée, ni à la construction ni à la lecture du texte.
"""

from __future__ import annotations

from dataclasses import dataclass

from brain_core.autonomy.errors import InvalidAutonomyError
from brain_core.autonomy.levels import DEFAULT_AUTONOMY_LEVEL, AutonomyLevel
from brain_core.autonomy.validation import require_strict_bool


_POLICY_KEYS = frozenset({"palier_par_defaut", "auto_merge"})


@dataclass(frozen=True)
class AutonomyPolicy:
    """Plafond écrit par la politique. Le départ, sans précision, est A0."""

    level: AutonomyLevel = DEFAULT_AUTONOMY_LEVEL
    auto_merge: bool = False

    def __post_init__(self) -> None:
        if not isinstance(self.level, AutonomyLevel):
            raise InvalidAutonomyError(
                "Le champ 'level' doit être un palier A0, A1, A2 ou A3."
            )
        require_strict_bool(self.auto_merge, field_name="auto_merge")
        if self.auto_merge is not False:
            raise InvalidAutonomyError("La fusion automatique est interdite.")


def parse_policy(text: str) -> AutonomyPolicy:
    """Lit un texte de politique limité aux clés connues.

    Les clés absentes valent A0 et ``auto_merge: false``. Toute demande de
    fusion automatique est rejetée. Cette lecture n'applique aucune montée.
    """
    if not isinstance(text, str):
        raise InvalidAutonomyError("La politique doit être un texte.")

    found_level: AutonomyLevel | None = None
    found_auto_merge: bool | None = None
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
        elif value != "false":
            raise InvalidAutonomyError("La fusion automatique est interdite.")
        else:
            found_auto_merge = False

    return AutonomyPolicy(
        level=DEFAULT_AUTONOMY_LEVEL if found_level is None else found_level,
        auto_merge=False if found_auto_merge is None else found_auto_merge,
    )
