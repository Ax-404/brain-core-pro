#!/usr/bin/env python3
"""Contrôle CI S4 : signal de gouvernance, sans réseau et sans fusion."""

from __future__ import annotations

import subprocess  # nosec B404 # liste fixe
import sys
from pathlib import Path

from brain_core.diff_control import (
    Change,
    _choose_base,
    _public_motif,
    _requested_base,
    parse_name_status,
    touched_paths,
)
from brain_core.gouvernance_signal import controler_chemins, ecrire_signal, rendre


def main(argv: list[str] | None = None, root: Path | None = None) -> int:
    """Exit 0 si le contrôle a classé, 1 si la liste est vide ou illisible, 2 si git est refusé."""
    args = list(sys.argv[1:] if argv is None else argv)
    if _usage_refuse(args):
        sys.stdout.write("usage\n")
        return 2
    repo = root if root is not None else Path(__file__).resolve().parents[2]
    try:
        base = _choose_base(repo, _requested_base(args))
        chemins = _chemins(repo, base)
    except (OSError, ValueError) as error:
        sys.stdout.write(_public_motif(error) + "\n")
        return 2
    resultat = controler_chemins(chemins)
    sys.stdout.write(rendre(resultat))
    ecrire_signal(resultat)
    return resultat.code


def _usage_refuse(args: list[str]) -> bool:
    if not args:
        return False
    return len(args) != 2 or args[0] != "--base"


def _chemins(root: Path, base: str) -> tuple[str, ...]:
    status = _git_texte(root, ["diff", "--name-status", "--find-renames", f"{base}...HEAD"])
    rows = parse_name_status(status)
    if rows is None:
        raise ValueError("diff illisible")
    chemins: list[str] = []
    for kind, path, previous in rows:
        for item in touched_paths(Change(path, kind, (), previous)):
            if item not in chemins:
                chemins.append(item)
    return tuple(chemins)


def _git_texte(root: Path, args: list[str]) -> str:
    result = subprocess.run(  # nosec B603, B607 # liste fixe
        ["git", *args],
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
