#!/usr/bin/env python3
"""Contrôle CI : auteur et committer du lot, sans réseau."""

from __future__ import annotations

import os
import subprocess  # nosec B404 # liste fixe
import sys
from pathlib import Path

from brain_core.diff_control import _choose_base, _public_motif, _requested_base
from brain_core.identite_agent import controler_plage, rendre


_FORMAT = "%an <%ae>%x1f%cn <%ce>"
_TETE = "IDENTITE_TETE"


def main(argv: list[str] | None = None, root: Path | None = None) -> int:
    """Exit 0 si la plage est acceptée, 1 si elle est refusée, 2 si l'usage ou git est refusé."""
    args = list(sys.argv[1:] if argv is None else argv)
    if _usage_refuse(args):
        sys.stdout.write("usage\n")
        return 2
    repo = root if root is not None else Path(__file__).resolve().parents[2]
    try:
        base = _choose_base(repo, _requested_base(args))
        texte = _git_texte(repo, base, _borne(repo))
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


def _borne(root: Path) -> str:
    """Tête de la demande, ou HEAD hors pull request.

    Sur une pull request, checkout pose HEAD sur le commit de fusion
    de la forge. La plage s'arrête à la tête citée, pas à ce commit.
    """
    brut = os.environ.get(_TETE, "").strip()
    if not brut or set(brut) <= {"0"}:
        return "HEAD"
    return _choose_base(root, brut)


def _git_texte(root: Path, base: str, tete: str) -> str:
    result = subprocess.run(  # nosec B603, B607 # liste fixe
        ["git", "log", "--reverse", "--format=" + _FORMAT, f"{base}..{tete}"],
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
