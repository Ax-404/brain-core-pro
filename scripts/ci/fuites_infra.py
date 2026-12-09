#!/usr/bin/env python3
"""Contrôle CI : refuse un diff qui introduit une fuite d'infrastructure."""

from __future__ import annotations

import os
import re
import subprocess  # nosec B404 # liste fixe
import sys
from pathlib import Path

from brain_core.anti_slop import reference_refused, resolve_base
from brain_core.fuites_infra import controler_diff, rendre

_REV = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_./-]*")
_MOTIFS = frozenset(
    {
        "référence refusée",
        "base absente du clone",
        "git a refusé la base du diff",
        "diff illisible",
    }
)


def main(argv: list[str] | None = None, root: Path | None = None) -> int:
    """Lit le diff ``base...HEAD``, contrôle, exit 1 si fuite, 2 si git/diff échoue."""
    args = list(sys.argv[1:] if argv is None else argv)
    repo = root if root is not None else Path(__file__).resolve().parents[2]
    try:
        base = _choose_base(repo, _requested_base(args))
        # Octets bruts : le module marque ``illisible`` section par section.
        # Un décodage global ``errors=replace`` avant l'appel masquerait l'échec.
        brut = _git_octets(repo, ["diff", "-U0", "--find-renames", f"{base}...HEAD"])
    except (OSError, ValueError) as error:
        sys.stdout.write(_public_motif(error) + "\n")
        return 2
    resultat = controler_diff(brut)
    sys.stdout.write(rendre(resultat))
    return 0 if resultat.accepte else 1


def _requested_base(args: list[str]) -> str | None:
    if "--base" not in args:
        env = os.environ.get("DIFF_CONTROL_BASE", "").strip()
        return env or None
    index = args.index("--base")
    if index + 1 >= len(args):
        raise ValueError("référence refusée")
    return args[index + 1]


def _choose_base(root: Path, requested: str | None) -> str:
    if requested is not None and reference_refused(requested):
        raise ValueError("référence refusée")
    parent = _parent(root)
    chosen = resolve_base(requested, parent)
    if not _rev_ok(chosen):
        raise ValueError("référence refusée")
    if not _has_commit(root, chosen):
        raise ValueError("base absente du clone")
    return chosen


def _parent(root: Path) -> str:
    try:
        text = _git_texte(root, ["rev-parse", "HEAD^"]).strip()
    except OSError:
        return "HEAD"
    if _rev_ok(text):
        return text
    return "HEAD"


def _rev_ok(value: str) -> bool:
    if _REV.fullmatch(value) is None or ".." in value:
        return False
    return True


def _has_commit(root: Path, rev: str) -> bool:
    probe = subprocess.run(  # nosec B603, B607 # liste fixe
        ["git", "rev-parse", "--verify", "--quiet", rev + "^{commit}"],
        cwd=root,
        capture_output=True,
        text=True,
        check=False,
    )
    return probe.returncode == 0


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


def _git_texte(root: Path, args: list[str]) -> str:
    brut = _git_octets(root, args)
    try:
        return brut.decode("utf-8")
    except UnicodeDecodeError as error:
        raise OSError("git a refusé la base du diff") from error


def _public_motif(error: Exception) -> str:
    text = str(error).strip()
    if text in _MOTIFS:
        return text
    return "diff illisible"


if __name__ == "__main__":
    raise SystemExit(main())
