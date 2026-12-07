#!/usr/bin/env python3
"""Audit l'environnement installé. Les exceptions sont des --ignore-vuln explicites."""

from __future__ import annotations

import re
import subprocess  # nosec B404 # liste fixe
import sys
import tempfile
from dataclasses import dataclass
from datetime import date
from pathlib import Path


EXCEPTIONS_FILE = Path("docs") / "exceptions-pip-audit.md"
_HEADER = ("ID", "Paquet", "Raison", "Réexamen")
_PIN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*==[0-9A-Za-z][0-9A-Za-z.*+!_-]*$")
_VULN_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,80}$")
_LOCAL_EDITABLE_SUFFIX = "#egg=brain_core"


@dataclass(frozen=True)
class AuditException:
    """Exception documentée, transmise telle quelle à --ignore-vuln."""

    vuln_id: str
    package: str
    reason: str
    review: str


def parse_exceptions(text: str) -> tuple[AuditException, ...]:
    """Lit le tableau documenté. Un tableau sans ligne n'ignore aucune vulnérabilité."""
    rows = _table_rows(text)
    found: list[AuditException] = []
    seen: set[str] = set()
    for cells in rows:
        item = _exception(cells)
        if item.vuln_id in seen:
            raise ValueError("identifiant duplique")
        seen.add(item.vuln_id)
        found.append(item)
    return tuple(found)


def select_pins(lines: tuple[str, ...]) -> tuple[str, ...]:
    """Garde les paquets épinglés et retire seulement l'édition locale du projet."""
    kept: list[str] = []
    for line in lines:
        text = line.strip()
        if not text:
            continue
        if text.startswith("-e ") and text.endswith(_LOCAL_EDITABLE_SUFFIX):
            continue
        if _PIN.fullmatch(text) is None:
            raise ValueError("pin refuse")
        kept.append(text)
    if not kept:
        raise ValueError("environnement vide")
    return tuple(sorted(set(kept)))


def build_audit_command(requirement: str, vuln_ids: tuple[str, ...]) -> list[str]:
    """Construit l'appel pip-audit. Aucun identifiant n'est ajouté hors de la liste."""
    command = [
        sys.executable,
        "-m",
        "pip_audit",
        "--strict",
        "--no-deps",
        "--progress-spinner",
        "off",
        "--requirement",
        requirement,
    ]
    for vuln_id in vuln_ids:
        command.extend(["--ignore-vuln", vuln_id])
    return command


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if args:
        sys.stderr.write("Usage : audit_dependances.py\n")
        return 2
    root = Path(__file__).resolve().parents[2]
    try:
        text = (root / EXCEPTIONS_FILE).read_text(encoding="utf-8")
        exceptions = parse_exceptions(text)
        pins = select_pins(_freeze())
    except (OSError, ValueError):
        sys.stderr.write("Erreur : audit des dependances impossible.\n")
        return 2
    requirement = _write_requirements(pins)
    try:
        command = build_audit_command(
            requirement,
            tuple(item.vuln_id for item in exceptions),
        )
        result = subprocess.run(command, check=False)  # nosec B603 # liste fixe
    finally:
        Path(requirement).unlink(missing_ok=True)
    if result.returncode not in {0, 1}:
        return 2
    return result.returncode


def _table_rows(text: str) -> tuple[tuple[str, str, str, str], ...]:
    header = "| " + " | ".join(_HEADER) + " |"
    lines = text.splitlines()
    start = _header_index(lines, header)
    if not _separator(lines[start + 1]):
        raise ValueError("separateur absent")
    rows: list[tuple[str, str, str, str]] = []
    for line in lines[start + 2 :]:
        stripped = line.strip()
        if not stripped:
            break
        if not stripped.startswith("|"):
            break
        cells = _cells(stripped)
        if len(cells) != 4:
            raise ValueError("ligne incomplete")
        rows.append((cells[0], cells[1], cells[2], cells[3]))
    return tuple(rows)


def _header_index(lines: list[str], header: str) -> int:
    for index, line in enumerate(lines):
        if line.strip() == header:
            if index + 1 >= len(lines):
                raise ValueError("separateur absent")
            return index
    raise ValueError("tableau absent")


def _separator(line: str) -> bool:
    cells = _cells(line.strip())
    if len(cells) != 4:
        return False
    return all(re.fullmatch(r"-+", cell) for cell in cells)


def _cells(line: str) -> tuple[str, ...]:
    parts = [part.strip() for part in line.strip().strip("|").split("|")]
    return tuple(parts)


def _exception(cells: tuple[str, str, str, str]) -> AuditException:
    vuln_id, package, reason, review = cells
    if _VULN_ID.fullmatch(vuln_id) is None:
        raise ValueError("identifiant illisible")
    if not package or not reason:
        raise ValueError("ligne incomplete")
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", review) is None:
        raise ValueError("date illisible")
    date.fromisoformat(review)
    return AuditException(vuln_id, package, reason, review)


def _freeze() -> tuple[str, ...]:
    result = subprocess.run(  # nosec B603 # liste fixe
        [sys.executable, "-m", "pip", "freeze", "--all"],
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode != 0:
        raise OSError("inventaire indisponible")
    return tuple(result.stdout.splitlines())


def _write_requirements(pins: tuple[str, ...]) -> str:
    handle = tempfile.NamedTemporaryFile("w", encoding="utf-8", delete=False)
    try:
        handle.write("\n".join(pins) + "\n")
    finally:
        handle.close()
    return handle.name


if __name__ == "__main__":
    raise SystemExit(main())
