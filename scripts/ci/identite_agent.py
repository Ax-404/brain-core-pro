#!/usr/bin/env python3
"""Contrôle CI : auteur et committer du lot, sans réseau."""

from __future__ import annotations

import subprocess  # nosec B404 # liste fixe
import sys
from pathlib import Path

from brain_core.diff_control import _choose_base, _public_motif, _requested_base
from brain_core.identite_agent import controler_plage, rendre


_FORMAT = "%an <%ae>%x1f%cn <%ce>"


def main(argv: list[str] | None = None, root: Path | None = None) -> int:
    """Exit 0 si la plage est acceptée, 1 si elle est refusée, 2 si l'usage ou git est refusé."""
    args = list(sys.argv[1:] if argv is None else argv)
    if _usage_refuse(args):
        sys.stdout.write("usage\n")
        return 2
    repo = root if root is not None else Path(__file__).resolve().parents[2]
    try:
        base = _choose_base(repo, _requested_base(args))
        texte = _git_texte(repo, base)
    except (OSError, ValueError) as error:
        sys.stdout.write(_public_motif(error) + "\n")
        return 2
    resultat = controler_plage(texte)
    sys.stdout.write(rendre(resultat))
    return 0 if resultat.accepte else 1


def _usage_refuse(args: list[str]) -> bool:
    if not args:
        return False
    return len(args) != 2 or args[0] != "--base"


def _git_texte(root: Path, base: str) -> str:
    result = subprocess.run(  # nosec B603, B607 # liste fixe
        ["git", "log", "--reverse", "--format=" + _FORMAT, f"{base}..HEAD"],
        cwd=root,
        capture_output=True,
        check=False,
    )
    if result.returncode != 0:
        raise OSError("git a refusé la base du diff")
    try:
        return result.stdout.decode("utf-8")
    except UnicodeDecodeError as error:
        raise OSError("git a refusé la base du diff") from error


if __name__ == "__main__":
    raise SystemExit(main())
