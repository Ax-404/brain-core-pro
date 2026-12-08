#!/usr/bin/env python3
"""Frontières d'import alignées sur les six zones de ``docs/zones-diff.yml``."""

from __future__ import annotations

import subprocess  # nosec B404 # liste fixe
import sys


def main(argv: list[str] | None = None) -> int:
    """Exécute lint-imports ; échec bloquant."""
    del argv
    completed = subprocess.run(  # nosec B603 # liste fixe
        [sys.executable, "-m", "importlinter.cli"],
        check=False,
    )
    return 0 if completed.returncode == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
