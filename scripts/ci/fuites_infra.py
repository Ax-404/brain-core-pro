#!/usr/bin/env python3
"""Contrôle CI : refuse un diff qui introduit une fuite d'infrastructure."""

from __future__ import annotations

import subprocess  # nosec B404 # liste fixe
import sys
from pathlib import Path

from brain_core.diff_control import _choose_base, _public_motif, _requested_base
from brain_core.fuites_infra import controler_diff, rendre


def main(argv: list[str] | None = None, root: Path | None = None) -> int:
    """Lit le diff ``base...HEAD`` en octets, exit 1 si fuite, 2 si git échoue."""
    args = list(sys.argv[1:] if argv is None else argv)
    repo = root if root is not None else Path(__file__).resolve().parents[2]
    try:
        base = _choose_base(repo, _requested_base(args))
        # Octets bruts : un decode global errors=replace masquerait l'illisible.
        brut = _git_octets(repo, ["diff", "-U0", "--find-renames", f"{base}...HEAD"])
    except (OSError, ValueError) as error:
        sys.stdout.write(_public_motif(error) + "\n")
        return 2
    resultat = controler_diff(brut)
    sys.stdout.write(rendre(resultat))
    return 0 if resultat.accepte else 1


def _git_octets(root: Path, args: list[str]) -> bytes:
    result = subprocess.run(  # nosec B603, B607 # liste fixe
        ["git", *args],
        cwd=root,
        capture_output=True,
        check=False,
    )
    if result.returncode != 0:
        raise OSError("git a refusé la base du diff")
    return result.stdout


if __name__ == "__main__":
    raise SystemExit(main())
