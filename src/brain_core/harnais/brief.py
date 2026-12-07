"""Lecture du brief d'une issue, sans écriture et sans journal.

Trois lignes exactes, dans cet ordre, sans espace avant ni après.
Le texte d'une section va de la ligne suivante au titre suivant, ou à la fin.
"""

from __future__ import annotations


_TITLES = ("### OBJECTIF", "### FINI QUAND", "### JAMAIS")
_FOLDED = frozenset(title.casefold() for title in _TITLES)
_CONSIGNE = (
    "Oui chef\n\n"
    "Reformule l'objectif, le critère de fin et les interdits avant de coder."
)


def read_brief(body: str) -> tuple[str, str, str] | None:
    """Trois textes non vides, ou rien si le brief est incomplet."""
    if not isinstance(body, str) or body.strip() == "":
        return None
    lines = body.splitlines()
    found: list[tuple[int, str]] = []
    for index, line in enumerate(lines):
        kind = _heading(line)
        if kind == "":
            return None
        if kind is not None:
            found.append((index, kind))
    if tuple(kind for _index, kind in found) != _TITLES:
        return None
    texts: list[str] = []
    for position, (index, _title) in enumerate(found):
        end = found[position + 1][0] if position + 1 < len(found) else len(lines)
        text = "\n".join(lines[index + 1 : end]).strip()
        if text == "":
            return None
        texts.append(text)
    return (texts[0], texts[1], texts[2])


def agent_text(body: str) -> str | None:
    """Brief envoyé à l'agent. Rien si le corps n'est pas un brief."""
    fields = read_brief(body)
    if fields is None:
        return None
    objectif, fini, jamais = fields
    return (
        f"{_CONSIGNE}\n\n"
        f"### OBJECTIF\n{objectif}\n"
        f"### FINI QUAND\n{fini}\n"
        f"### JAMAIS\n{jamais}"
    )


def _heading(line: str) -> str | None:
    if line in _TITLES:
        return line
    if line.strip().casefold() in _FOLDED:
        return ""
    return None
