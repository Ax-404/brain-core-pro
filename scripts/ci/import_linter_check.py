#!/usr/bin/env python3
"""Frontières d'import alignées sur les six zones de ``docs/zones-diff.yml``.

``python -m importlinter.cli`` (2.17) sort 0 sans lire les contrats.
L'API ``lint_imports`` charge les contrats mais appelle ``dictConfig`` sans
``disable_existing_loggers: false``, ce qui casse ``assertLogs`` dans pytest.
On lance donc ``lint-imports`` dans un sous-processus isolé.
"""

from __future__ import annotations

import re
import subprocess  # nosec B404 # liste fixe
import sys
from pathlib import Path


_SUMMARY = re.compile(
    r"^Contracts:\s*(?P<kept>\d+)\s+kept,\s*(?P<broken>\d+)\s+broken\.?\s*$",
    re.MULTILINE,
)
EXPECTED_MIN = 1
_CHILD = (
    "from importlinter.cli import lint_imports; "
    "raise SystemExit(lint_imports(no_logo=True))"
)


def parse_summary(text: str) -> tuple[int, int] | None:
    """Lit ``Contracts: N kept, M broken``. ``None`` si absente."""
    match = _SUMMARY.search(text)
    if match is None:
        return None
    return int(match.group("kept")), int(match.group("broken"))


def evaluate(text: str, exit_code: int) -> int:
    """Échoue si aucun contrat n'a été évalué, ou si lint-imports a refusé."""
    summary = parse_summary(text)
    if summary is None:
        sys.stderr.write("import-linter : aucun contrat charge\n")
        return 1
    kept, broken = summary
    if kept + broken < EXPECTED_MIN:
        sys.stderr.write("import-linter : aucun contrat evalue\n")
        return 1
    if broken or exit_code != 0:
        return 1
    return 0


def lint_imports_command() -> list[str]:
    """Commande ``lint-imports`` à côté de l'interpréteur courant, sinon repli."""
    scripts = Path(sys.executable).resolve().parent
    for name in ("lint-imports", "lint-imports.exe"):
        candidate = scripts / name
        if candidate.is_file():
            return [str(candidate), "--no-logo"]
    return [sys.executable, "-c", _CHILD]


def run_lint_imports() -> tuple[int, str]:
    """Exécute lint-imports hors process (logging du parent intact)."""
    completed = subprocess.run(  # nosec B603 # liste fixe
        lint_imports_command(),
        check=False,
        capture_output=True,
        text=True,
    )
    output = completed.stdout or ""
    if completed.stderr:
        sys.stderr.write(completed.stderr)
    return int(completed.returncode), output


def main(argv: list[str] | None = None) -> int:
    """Lance lint-imports en sous-processus et exige au moins un contrat évalué."""
    del argv
    code, output = run_lint_imports()
    if output:
        sys.stdout.write(output)
        if not output.endswith("\n"):
            sys.stdout.write("\n")
    return evaluate(output, code)


if __name__ == "__main__":
    raise SystemExit(main())
