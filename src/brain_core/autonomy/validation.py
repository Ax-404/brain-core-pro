"""Validations strictes partagées par le domaine d'autonomie."""

from __future__ import annotations

from datetime import datetime

from brain_core.autonomy.errors import InvalidAutonomyError


def require_non_empty_str(value: object, *, field_name: str) -> str:
    """Vérifie qu'un champ est une chaîne non vide."""
    if not isinstance(value, str) or not value.strip():
        raise InvalidAutonomyError(
            f"Le champ {field_name!r} doit être une chaîne non vide."
        )
    return value


def require_opaque_reference(value: object, *, field_name: str) -> str:
    """Vérifie qu'une référence est un identifiant opaque, sans URL."""
    text = require_non_empty_str(value, field_name=field_name)
    if "://" in text or text.strip().startswith("//"):
        raise InvalidAutonomyError(
            f"Le champ {field_name!r} doit être une référence opaque, sans URL."
        )
    return text


def require_strict_bool(value: object, *, field_name: str) -> bool:
    """Vérifie qu'un champ est un booléen strict."""
    if type(value) is not bool:
        raise InvalidAutonomyError(
            f"Le champ {field_name!r} doit être un booléen strict."
        )
    return value


def require_aware_datetime(value: object, *, field_name: str) -> datetime:
    """Vérifie qu'un champ est un datetime conscient du fuseau."""
    if not isinstance(value, datetime):
        raise InvalidAutonomyError(
            f"Le champ {field_name!r} doit être un datetime."
        )
    if value.tzinfo is None or value.tzinfo.utcoffset(value) is None:
        raise InvalidAutonomyError(
            f"Le champ {field_name!r} doit être un datetime conscient du fuseau."
        )
    return value


def require_reason_tuple(
    value: object,
    *,
    field_name: str = "reasons",
) -> tuple[str, ...]:
    """Vérifie qu'un champ est un tuple de motifs non vides."""
    if not isinstance(value, tuple) or not all(
        isinstance(item, str) and item.strip() for item in value
    ):
        raise InvalidAutonomyError(
            f"Le champ {field_name!r} doit être un tuple de chaînes non vides."
        )
    return value
