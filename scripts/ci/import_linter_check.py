#!/usr/bin/env python3
"""Frontières d'import alignées sur les six zones de ``docs/zones-diff.yml``.

``python -m importlinter.cli`` (2.17) affiche l'aide et sort 0 sans lire les
contrats. On appelle l'API ``lint_imports``, équivalente à ``lint-imports``.
"""

from __future__ import annotations

import re
import sys
from io import StringIO


_SUMMARY = re.compile(
    r"^Contracts:\s*(?P<kept>\d+)\s+kept,\s*(?P<broken>\d+)\s+broken\.?\s*$",
    re.MULTILINE,
)
EXPECTED_MIN = 1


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


def run_lint_imports() -> tuple[int, str]:
    """Exécute l'API ``lint_imports`` (même effet que la commande ``lint-imports``)."""
    from importlinter.cli import lint_imports

    buffer = StringIO()
    stdout = sys.stdout
    try:
        sys.stdout = buffer
        code = lint_imports(no_logo=True)
    finally:
        sys.stdout = stdout
    return int(code), buffer.getvalue()


def main(argv: list[str] | None = None) -> int:
    """Lance lint-imports via l'API et exige au moins un contrat évalué."""
    del argv
    code, output = run_lint_imports()
    if output:
        sys.stdout.write(output)
        if not output.endswith("\n"):
            sys.stdout.write("\n")
    return evaluate(output, code)


if __name__ == "__main__":
    raise SystemExit(main())
