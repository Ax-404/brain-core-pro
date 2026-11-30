"""Choix du harnais et du modèle à partir des étiquettes.

Le titre et le corps ne sont pas lus. Sans marque de difficulté, la demande
de l'auteur est le profil ordinaire.
"""

from __future__ import annotations

from brain_core.harnais.errors import HarnessRefusedError
from brain_core.harnais.port import AuthorRoute


DEFAULT_HARNESS_ID = "cursor"
HARNESS_LABEL_PREFIX = "brain/harness-"
DIFFICULTY_MARK = "brain/difficile"
ORDINARY_PROFILE = "default"
DIFFICULT_MODEL = "grok-4.7"
DIFFICULT_CONTEXT = "256k"
DIFFICULT_EFFORT = "high"
DEFAULT_HARNESS_KEY = "harnais_par_defaut"


def known_harness_ids(extra: tuple[str, ...] = ()) -> frozenset[str]:
    """Registre connu. Le défaut est l'identifiant ``cursor``."""
    found = {DEFAULT_HARNESS_ID}
    for identifier in extra:
        found.add(_require_identifier(identifier))
    return frozenset(found)


def validate_known(known: frozenset[str]) -> frozenset[str]:
    """Vérifie que chaque identifiant connu est un jeton opaque."""
    if not isinstance(known, frozenset) or not known:
        raise HarnessRefusedError()
    return frozenset(_require_identifier(item) for item in known)


def resolve_harness_id(
    labels: tuple[str, ...],
    *,
    default: str = DEFAULT_HARNESS_ID,
    known: frozenset[str] | None = None,
) -> str:
    """Retourne le harnais de l'issue.

    Sans étiquette ``brain/harness-<identifiant>``, le défaut s'applique.
    Plusieurs étiquettes, ou un identifiant inconnu, refusent.
    """
    registry = known_harness_ids() if known is None else validate_known(known)
    chosen = _require_identifier(default)
    if chosen not in registry:
        raise HarnessRefusedError()
    if not isinstance(labels, tuple):
        raise HarnessRefusedError()
    found: list[str] = []
    for label in labels:
        if not isinstance(label, str):
            raise HarnessRefusedError()
        if not label.startswith(HARNESS_LABEL_PREFIX):
            continue
        found.append(_require_identifier(label[len(HARNESS_LABEL_PREFIX) :]))
    if not found:
        return chosen
    if len(found) != 1 or found[0] not in registry:
        raise HarnessRefusedError()
    return found[0]


def author_route(labels: tuple[str, ...], *, credit_limited: bool) -> AuthorRoute:
    """Demande de l'auteur. Le relecteur n'est pas construit ici."""
    if type(credit_limited) is not bool or not isinstance(labels, tuple):
        raise HarnessRefusedError()
    if not all(isinstance(label, str) for label in labels):
        raise HarnessRefusedError()
    if credit_limited and DIFFICULTY_MARK in labels:
        return AuthorRoute(
            profile=DIFFICULT_MODEL,
            context=DIFFICULT_CONTEXT,
            effort=DIFFICULT_EFFORT,
            fast_mode=False,
        )
    return AuthorRoute(profile=ORDINARY_PROFILE)


def read_default_harness(text: str) -> str:
    """Lit seulement la clé du harnais par défaut.

    Les autres clés du fichier sont ignorées. Un hôte ou un jeton est refusé.
    """
    if not isinstance(text, str):
        raise HarnessRefusedError()
    found: str | None = None
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or ":" not in line:
            continue
        key, raw_value = line.split(":", 1)
        if key.strip() != DEFAULT_HARNESS_KEY:
            continue
        if found is not None:
            raise HarnessRefusedError()
        found = _require_identifier(raw_value.strip())
    if found is None:
        raise HarnessRefusedError()
    return found


def _require_identifier(value: object) -> str:
    if not isinstance(value, str) or not value.strip() or value != value.strip():
        raise HarnessRefusedError()
    if any(mark in value for mark in ("://", "@", "/", "\\", " ", "\t")):
        raise HarnessRefusedError()
    return value
