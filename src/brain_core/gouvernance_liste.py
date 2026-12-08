"""Liste unique des chemins de gouvernance.

Le fichier ``docs/gouvernance.yml`` (copie empaquetée ``gouvernance.yml``)
est la seule source. ``fusion_policy`` et ``qualification`` le lisent ici.
"""

from __future__ import annotations

from importlib import resources
from pathlib import Path

_CONFIG_NAME = "gouvernance.yml"
_REPO_CONFIG = Path(__file__).resolve().parents[2] / "docs" / _CONFIG_NAME
_PACKAGE_CONFIG = Path(__file__).resolve().parent / _CONFIG_NAME
_KEY = "chemins"


def load_governance_paths(text: str | None = None) -> tuple[str, ...] | None:
    """Chemins et préfixes de gouvernance.

    ``None`` si le texte ou le fichier est illisible. Un tuple vide si la
    clé est absente ou sans entrée. Un chemin se terminant par ``/`` est un
    préfixe de répertoire.
    """
    raw = text if text is not None else _config_text()
    if raw is None:
        return None
    return _parse_paths(raw)


def path_is_governance(path: str, listed: tuple[str, ...] | None = None) -> bool:
    """Vrai si le chemin touche une entrée de la liste unique."""
    entries = listed if listed is not None else load_governance_paths()
    if not entries:
        return False
    normal = _normal_path(path)
    if any(_touches(normal, item) for item in entries):
        return True
    return any("ruleset" in part for part in normal.split("/"))


def _config_text() -> str | None:
    if _REPO_CONFIG.is_file():
        try:
            return _REPO_CONFIG.read_text(encoding="utf-8")
        except OSError:
            pass
    try:
        return resources.files("brain_core").joinpath(_CONFIG_NAME).read_text(
            encoding="utf-8"
        )
    except (OSError, FileNotFoundError):
        if not _PACKAGE_CONFIG.is_file():
            return None
        try:
            return _PACKAGE_CONFIG.read_text(encoding="utf-8")
        except OSError:
            return None


def _parse_paths(text: str) -> tuple[str, ...] | None:
    if not isinstance(text, str) or not text.strip():
        return None
    found: list[str] = []
    in_list = False
    for raw_line in text.splitlines():
        line = raw_line.split("#", 1)[0].rstrip()
        if not line.strip():
            continue
        stripped = line.strip()
        if not in_list:
            if stripped == f"{_KEY}:":
                in_list = True
            continue
        if line[:1] not in (" ", "\t"):
            break
        if not stripped.startswith("- "):
            return None
        item = stripped[2:].strip().strip("'\"")
        if not item or "\x00" in item:
            return None
        found.append(item)
    if not in_list:
        return None
    return tuple(found)


def _touches(path: str, listed: str) -> bool:
    if listed.endswith("/"):
        directory = listed.rstrip("/")
        return path == directory or path.startswith(listed)
    return path == listed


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
