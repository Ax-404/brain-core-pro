#!/usr/bin/env python3
"""Détection de code mort. Les exceptions viennent d'un tableau versionné."""

from __future__ import annotations

import re
import subprocess  # nosec B404 # liste fixe
import sys
from dataclasses import dataclass
from pathlib import Path


EXCEPTIONS_FILE = Path("docs") / "exceptions-vulture.md"
TARGETS = ("src", "scripts")
MIN_CONFIDENCE = 80
_HEADER = ("Symbole", "Fichier", "Raison", "Réexamen")
_FINDING = re.compile(
    r"^(?P<path>.+):(?P<line>\d+): unused (?P<kind>\S+) '(?P<name>[^']+)' "
    r"\((?P<confidence>\d+)% confidence\)$"
)


@dataclass(frozen=True)
class VultureException:
    """Exception documentée : symbole et fichier relatifs au dépôt."""

    symbol: str
    path: str
    reason: str
    review: str


@dataclass(frozen=True)
class Finding:
    """Signal vulture normalisé."""

    path: str
    line: int
    kind: str
    name: str
    confidence: int

    @property
    def key(self) -> tuple[str, str]:
        return (self.name, self.path)


def parse_exceptions(text: str) -> tuple[VultureException, ...]:
    """Lit le tableau. Sans ligne de donnée, aucune exception."""
    rows = _table_rows(text)
    found: list[VultureException] = []
    seen: set[tuple[str, str]] = set()
    for cells in rows:
        item = _exception(cells)
        key = (item.symbol, item.path)
        if key in seen:
            raise ValueError("exception dupliquee")
        seen.add(key)
        found.append(item)
    return tuple(found)


def parse_findings(text: str) -> tuple[Finding, ...]:
    """Parse la sortie texte de vulture."""
    found: list[Finding] = []
    for raw in text.splitlines():
        line = raw.strip()
        if not line:
            continue
        match = _FINDING.fullmatch(line)
        if match is None:
            raise ValueError("sortie vulture illisible")
        found.append(
            Finding(
                path=match.group("path"),
                line=int(match.group("line")),
                kind=match.group("kind"),
                name=match.group("name"),
                confidence=int(match.group("confidence")),
            )
        )
    return tuple(found)


def unexplained(
    findings: tuple[Finding, ...],
    exceptions: tuple[VultureException, ...],
) -> tuple[Finding, ...]:
    """Signaux sans entrée dans le tableau versionné."""
    allowed = {(item.symbol, item.path) for item in exceptions}
    return tuple(item for item in findings if item.key not in allowed)


def build_command() -> list[str]:
    """Appel vulture épinglé sur les cibles du dépôt."""
    return [
        sys.executable,
        "-m",
        "vulture",
        *TARGETS,
        f"--min-confidence={MIN_CONFIDENCE}",
    ]


def main(argv: list[str] | None = None) -> int:
    """Exécute vulture et échoue sur un signal non documenté."""
    del argv
    text = EXCEPTIONS_FILE.read_text(encoding="utf-8")
    exceptions = parse_exceptions(text)
    completed = subprocess.run(  # nosec B603 # liste fixe
        build_command(),
        check=False,
        capture_output=True,
        text=True,
    )
    output = completed.stdout
    if completed.returncode not in {0, 1, 3}:
        sys.stderr.write(completed.stderr or output or "vulture a refuse\n")
        return 1
    findings = parse_findings(output)
    leftover = unexplained(findings, exceptions)
    if leftover:
        for item in leftover:
            sys.stderr.write(
                f"{item.path}:{item.line}: unused {item.kind} '{item.name}' "
                f"({item.confidence}% confidence)\n"
            )
        return 1
    return 0


def _table_rows(text: str) -> list[tuple[str, str, str, str]]:
    lines = [line.strip() for line in text.splitlines() if line.strip().startswith("|")]
    if len(lines) < 2:
        raise ValueError("tableau vulture illisible")
    header = _cells(lines[0])
    if header != _HEADER:
        raise ValueError("entete vulture illisible")
    if not _separator(lines[1]):
        raise ValueError("separateur vulture illisible")
    rows: list[tuple[str, str, str, str]] = []
    for line in lines[2:]:
        cells = _cells(line)
        if len(cells) != 4:
            raise ValueError("ligne vulture illisible")
        rows.append((cells[0], cells[1], cells[2], cells[3]))
    return rows


def _cells(line: str) -> tuple[str, ...]:
    parts = [part.strip() for part in line.strip().strip("|").split("|")]
    return tuple(parts)


def _separator(line: str) -> bool:
    cells = _cells(line)
    return len(cells) == 4 and all(set(cell) <= {"-", ":"} and "-" in cell for cell in cells)


def _exception(cells: tuple[str, str, str, str]) -> VultureException:
    symbol, path, reason, review = cells
    if not symbol or not path or not reason or not review:
        raise ValueError("exception vulture incomplete")
    if path.startswith("/") or "://" in path or ".." in path.split("/"):
        raise ValueError("chemin d exception refuse")
    return VultureException(symbol=symbol, path=path, reason=reason, review=review)


if __name__ == "__main__":
    raise SystemExit(main())
