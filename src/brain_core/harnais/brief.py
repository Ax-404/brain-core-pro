"""Lecture du brief d'une issue, sans écriture et sans journal.

Sept titres exacts, dans cet ordre, sans espace avant ni après.
Le texte d'une section va de la ligne suivante au titre suivant, ou à la fin.
Les guillemets typographiques des titres sont normalisés avant le match.
"""

from __future__ import annotations

from dataclasses import dataclass


_TITLES = (
    "### OBJECTIF",
    "### FINI QUAND",
    "### JAMAIS",
    "### CRITÈRES D'ACCEPTATION",
    "### FICHIERS CONCERNÉS",
    "### HORS PÉRIMÈTRE",
    "### TESTS ATTENDUS",
)
_CHAMPS = (
    "objectif",
    "fini quand",
    "jamais",
    "critères d'acceptation",
    "fichiers concernés",
    "hors périmètre",
    "tests attendus",
)
_CONSIGNE = (
    "Oui chef\n\n"
    "Reformule l'objectif, le critère de fin et les interdits avant de coder."
)


@dataclass(frozen=True)
class ControleFiche:
    """Résultat déterministe du contrôle de fiche story."""

    accepte: bool
    motif: str
    champ: str


def controler_fiche(source: str | object) -> ControleFiche:
    """Contrôle une fiche en mémoire ou sur disque, sans lever d'exception."""
    if isinstance(source, str):
        body = source
    else:
        reader = getattr(source, "read_text", None)
        if not callable(reader):
            return ControleFiche(False, "brief_incomplet", _CHAMPS[0])
        try:
            body = reader(encoding="utf-8")
        except FileNotFoundError:
            return ControleFiche(False, "fiche_absente", "")
        except (OSError, UnicodeDecodeError):
            return ControleFiche(False, "fiche_illisible", "")
        if not isinstance(body, str):
            return ControleFiche(False, "fiche_illisible", "")
    parsed = _parse(body)
    if parsed is None:
        return ControleFiche(False, "brief_incomplet", _first_gap(body))
    return ControleFiche(True, "", "")


def read_brief(body: str) -> tuple[str, str, str] | None:
    """Trois textes non vides, ou rien si le brief est incomplet."""
    if not isinstance(body, str) or body.strip() == "":
        return None
    parsed = _parse(body)
    if parsed is None:
        return None
    return (parsed[0], parsed[1], parsed[2])


def agent_text(body: str) -> str | None:
    """Brief envoyé à l'agent. Rien si le corps n'est pas un brief."""
    if not isinstance(body, str) or body.strip() == "":
        return None
    parsed = _parse(body)
    if parsed is None or len(parsed) != len(_TITLES):
        return None
    blocs = [f"{titre}\n{texte}" for titre, texte in zip(_TITLES, parsed)]
    return f"{_CONSIGNE}\n\n" + "\n".join(blocs)


def _parse(body: str) -> tuple[str, ...] | None:
    lines = body.splitlines()
    found = _headings(lines)
    if tuple(title for _index, title in found) != _TITLES:
        return None
    texts: list[str] = []
    for position, (index, _title) in enumerate(found):
        end = found[position + 1][0] if position + 1 < len(found) else len(lines)
        text = "\n".join(lines[index + 1 : end]).strip()
        if text == "":
            return None
        texts.append(text)
    return tuple(texts)


def _first_gap(body: str) -> str:
    lines = body.splitlines()
    found = _headings(lines)
    titles = tuple(title for _index, title in found)
    for index, expected in enumerate(_TITLES):
        if index >= len(titles) or titles[index] != expected:
            return _CHAMPS[index]
    for position, (line_index, _title) in enumerate(found):
        end = found[position + 1][0] if position + 1 < len(found) else len(lines)
        if "\n".join(lines[line_index + 1 : end]).strip() == "":
            return _CHAMPS[position]
    return _CHAMPS[0]


def _headings(lines: list[str]) -> list[tuple[int, str]]:
    found: list[tuple[int, str]] = []
    for index, line in enumerate(lines):
        kind = _heading(line)
        if kind is not None:
            found.append((index, kind))
    return found


def _heading(line: str) -> str | None:
    normalized = _normalize_title_line(line)
    if normalized in _TITLES:
        return normalized
    return None


def _normalize_title_line(line: str) -> str:
    mapped = (
        line.replace("\u2018", "'")
        .replace("\u2019", "'")
        .replace("\u201c", '"')
        .replace("\u201d", '"')
    )
    if not mapped.startswith("### "):
        return mapped
    rest = mapped[4:]
    if len(rest) >= 2 and rest[0] == rest[-1] and rest[0] in "\"'":
        rest = rest[1:-1]
    return f"### {rest}"
