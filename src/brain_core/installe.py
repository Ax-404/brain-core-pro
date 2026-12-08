"""SHA du code installé.

Le fichier embarqué ``INSTALLED_SHA`` porte quarante hexadécimaux. Infra
l'écrit à l'installation. Absent ou illisible, la promotion refuse.
"""

from __future__ import annotations

from importlib import resources

from brain_core.statut import sha_ok

_RESOURCE = "INSTALLED_SHA"


def installed_sha(*, override: str | None = None) -> str:
    """SHA embarqué. ``override`` sert aux essais. Sinon le fichier du paquet."""
    if override is not None:
        text = override.strip() if isinstance(override, str) else ""
        return text if sha_ok(text) else ""
    try:
        raw = resources.files("brain_core").joinpath(_RESOURCE).read_text(encoding="utf-8")
    except (OSError, FileNotFoundError, TypeError, ValueError):
        return ""
    text = raw.strip()
    return text if sha_ok(text) else ""


def resolve_reference_sha(*, requested: str | None, installed: str) -> str:
    """Référence = code installé. ``--sha`` doit coïncider, sinon chaîne vide."""
    if not sha_ok(installed):
        return ""
    if requested is None:
        return installed
    if not isinstance(requested, str) or not sha_ok(requested):
        return ""
    if requested != installed:
        return ""
    return installed
