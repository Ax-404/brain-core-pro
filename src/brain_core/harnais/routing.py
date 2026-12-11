"""Choix du harnais et du modèle à partir des étiquettes.

Le titre et le corps ne sont pas lus. Sans marque de difficulté, la demande
de l'auteur est le profil ordinaire. Le registre des quotas est lu sur le
texte du fichier, avant tout démarrage.
"""

from __future__ import annotations

from dataclasses import dataclass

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
_ADMISSIBLE = "admissible"
_EPUISE = "epuise"
_QUOTAS = frozenset({_ADMISSIBLE, _EPUISE})
_REGISTRY_FILE = "docs/registre-harnais.yml"


@dataclass(frozen=True)
class HarnessRegistry:
    """Texte injecté ou chemin local. Le texte prime sur le chemin."""

    text: str | None = None
    path: str | None = None


def known_harness_ids(extra: tuple[str, ...] = ()) -> frozenset[str]:
    """Registre connu : ``cursor`` en dur, plus les identifiants du fichier."""
    found = {DEFAULT_HARNESS_ID}
    _default, entries = load_harness_registry()
    for identifier, _quota in entries:
        found.add(identifier)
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


def read_harness_registry(text: str) -> tuple[str, tuple[tuple[str, str], ...]]:
    """Lit le défaut et le quota de chaque harnais, dans l'ordre du texte."""
    rows = _registry_rows(text)
    default = _one_default(rows)
    entries = _quota_entries(rows)
    if default not in {identifier for identifier, _quota in entries}:
        raise HarnessRefusedError()
    return default, entries


def load_harness_registry(
    source: HarnessRegistry | None = None,
) -> tuple[str, tuple[tuple[str, str], ...]]:
    """Charge le texte injecté ou le fichier, puis le lit."""
    if source is not None and not isinstance(source, HarnessRegistry):
        raise HarnessRefusedError()
    if source is not None and source.text is not None:
        raw = source.text
    else:
        chosen = None if source is None else source.path
        raw = _read_registry_file(chosen)
    return read_harness_registry(raw)


def require_admissible_quota(
    harness_id: str,
    entries: tuple[tuple[str, str], ...],
) -> None:
    """Refuse si l'identifiant n'a pas le quota admissible."""
    if not isinstance(harness_id, str) or not isinstance(entries, tuple):
        raise HarnessRefusedError()
    for identifier, quota in entries:
        if identifier == harness_id:
            if quota != _ADMISSIBLE:
                raise HarnessRefusedError()
            return
    raise HarnessRefusedError()


def _registry_rows(text: str) -> tuple[tuple[str, str], ...]:
    if not isinstance(text, str) or "://" in text or "@" in text:
        raise HarnessRefusedError()
    rows: list[tuple[str, str]] = []
    for raw_line in text.splitlines():
        row = _registry_row(raw_line)
        if row is not None:
            rows.append(row)
    if not rows:
        raise HarnessRefusedError()
    return tuple(rows)


def _registry_row(raw_line: str) -> tuple[str, str] | None:
    line = raw_line.strip()
    if not line or line.startswith("#"):
        return None
    if line.count(":") != 1:
        raise HarnessRefusedError()
    key, value = line.split(":", 1)
    return key.strip(), value.strip()


def _one_default(rows: tuple[tuple[str, str], ...]) -> str:
    found: str | None = None
    for key, value in rows:
        if key != DEFAULT_HARNESS_KEY:
            continue
        if found is not None:
            raise HarnessRefusedError()
        found = _require_identifier(value)
    if found is None:
        raise HarnessRefusedError()
    return found


def _quota_entries(rows: tuple[tuple[str, str], ...]) -> tuple[tuple[str, str], ...]:
    entries: list[tuple[str, str]] = []
    seen: set[str] = set()
    for key, value in rows:
        if key == DEFAULT_HARNESS_KEY:
            continue
        identifier = _require_identifier(key)
        if value not in _QUOTAS or identifier in seen:
            raise HarnessRefusedError()
        seen.add(identifier)
        entries.append((identifier, value))
    if not entries:
        raise HarnessRefusedError()
    return tuple(entries)


def _read_registry_file(path: str | None) -> str:
    target = _registry_target(path)
    try:
        with open(target, encoding="utf-8") as handle:
            return handle.read()
    except (OSError, UnicodeError):
        raise HarnessRefusedError() from None


def _registry_target(path: str | None) -> str:
    target = _default_registry_path() if path is None else path
    if not isinstance(target, str) or not target or target != target.strip():
        raise HarnessRefusedError()
    if "://" in target or "@" in target:
        raise HarnessRefusedError()
    return target


def _default_registry_path() -> str:
    here = __file__.replace("\\", "/")
    marker = "/src/brain_core/harnais/"
    index = here.rfind(marker)
    if index < 0:
        raise HarnessRefusedError()
    return here[:index] + "/" + _REGISTRY_FILE


def _require_identifier(value: object) -> str:
    if not isinstance(value, str) or not value.strip() or value != value.strip():
        raise HarnessRefusedError()
    if any(mark in value for mark in ("://", "@", "/", "\\", " ", "\t")):
        raise HarnessRefusedError()
    return value
