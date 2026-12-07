"""Dépôt autorisé au démarrage, en staging seulement.

La liste vient de ``BRAIN_ALLOWED_REPOSITORIES``. Elle n'est pas exigée
en prod. Aucune valeur n'est journalisée.
"""

from __future__ import annotations

import logging
import re
from collections.abc import Mapping

from brain_core.environnement import PROD, ProjectEnvError, environment_from_env


ALLOWED_REPOSITORIES_ENV = "BRAIN_ALLOWED_REPOSITORIES"
_LOG = logging.getLogger("brain_core.depot")
_CODES = frozenset({"absent", "empty", "malformed", "refused"})
_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,80}/[A-Za-z0-9][A-Za-z0-9._-]{0,80}$")


def repository_refusal(
    environ: Mapping[str, str],
    owner: str | None,
    repository: str | None,
) -> str | None:
    """Code de refus en staging, ou ``None`` si le démarrage peut continuer."""
    target = _candidate(owner, repository)
    if target is None:
        return None
    try:
        current = environment_from_env(environ)
    except ProjectEnvError:
        return None
    if current == PROD:
        return None
    return _list_refusal(environ, target)


def note_repository_refusal(code: str) -> None:
    """Journalise le code, jamais la liste ni le dépôt."""
    if code in _CODES:
        _LOG.warning("event=depot reason=%s", code)


def _candidate(owner: str | None, repository: str | None) -> str | None:
    if owner is not None and repository is not None:
        return f"{owner.strip()}/{repository.strip()}"
    if repository is not None and _NAME.fullmatch(repository.strip()) is not None:
        return repository.strip()
    return None


def _list_refusal(environ: Mapping[str, str], target: str) -> str | None:
    if ALLOWED_REPOSITORIES_ENV not in environ:
        return "absent"
    raw = environ.get(ALLOWED_REPOSITORIES_ENV)
    if not isinstance(raw, str):
        return "malformed"
    text = raw.strip()
    if text == "":
        return "empty"
    allowed = _names(text)
    if allowed is None:
        return "malformed"
    if target not in allowed:
        return "refused"
    return None


def _names(text: str) -> frozenset[str] | None:
    parts = tuple(part.strip() for part in text.split(","))
    if any(part == "" for part in parts):
        return None
    if any(_NAME.fullmatch(part) is None for part in parts):
        return None
    return frozenset(parts)
