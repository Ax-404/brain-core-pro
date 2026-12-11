#!/usr/bin/env python3
"""Contrôle CI : le job test n'ouvre pas de socket sortant ni de client modèle."""

from __future__ import annotations

import sys
from pathlib import Path

from brain_core.pas_reseau_ci import activer_garde, controler_chemin, rendre


def main(argv: list[str] | None = None, root: Path | None = None) -> int:
    """Exit 0 si le chemin est accepté, 1 s'il est refusé, 2 si l'usage est refusé."""
    args = list(sys.argv[1:] if argv is None else argv)
    if args:
        sys.stdout.write("usage\n")
        return 2
    activer_garde()
    repo = root if root is not None else Path(__file__).resolve().parents[2]
    resultat = controler_chemin(repo)
    sys.stdout.write(rendre(resultat))
    return 0 if resultat.accepte else 1


if __name__ == "__main__":
    raise SystemExit(main())
