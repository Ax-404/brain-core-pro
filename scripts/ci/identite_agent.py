#!/usr/bin/env python3
"""Contrôle CI : auteur et committer du lot, sans réseau.

Sur un push, la plage est ``base..HEAD``. Un commit de fusion humaine
(au moins deux parents, auteur et committer distincts, aucun des deux
n'est le login du lot) n'en fait pas partie. Les commits simples restent
contrôlés. Sur une pull request, la plage s'arrête à la tête demandée.
"""

from __future__ import annotations

import os
import subprocess  # nosec B404 # liste fixe
import sys
from pathlib import Path

from brain_core.diff_control import _choose_base, _public_motif, _requested_base
from brain_core.identite_agent import LOGIN_LOT, parser_identite
from brain_core.identite_agent import controler_plage, rendre


_FORMAT = "%P%x1f%an <%ae>%x1f%cn <%ce>"
_TETE = "IDENTITE_TETE"
_SEP = "\x1f"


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
        brut = result.stdout.decode("utf-8")
    except UnicodeDecodeError as error:
        raise OSError("git a refusé la base du diff") from error
    return _sans_fusion_humaine(brut)


def _sans_fusion_humaine(brut: str) -> str:
    """Retire les fusions humaines. Le reste est la plage du lot."""
    if brut == "":
        return brut
    gardes: list[str] = []
    for ligne in brut.splitlines():
        garde = _ligne_lot(ligne)
        if garde is None:
            continue
        gardes.append(garde)
    if not gardes:
        return ""
    return "\n".join(gardes) + "\n"


def _ligne_lot(ligne: str) -> str | None:
    """``None`` si fusion humaine. Sinon la ligne auteur et committer.

    ``splitlines`` coupe sur U+001E. Le préfixe des parents utilise donc
    le même U+001F que la paire d'identités, qui reste sur une ligne.
    """
    parents, sep, reste = ligne.partition(_SEP)
    if sep == "":
        return ligne
    if _fusion_humaine(parents, reste):
        return None
    return reste


def _fusion_humaine(parents: str, reste: str) -> bool:
    if len(parents.split()) < 2:
        return False
    gauche, sep, droite = reste.partition(_SEP)
    if sep == "" or _SEP in droite or droite == "":
        return False
    auteur = parser_identite(gauche)
    committer = parser_identite(droite)
    if auteur is None or committer is None or auteur == committer:
        return False
    return auteur.nom != LOGIN_LOT and committer.nom != LOGIN_LOT


if __name__ == "__main__":
    raise SystemExit(main())
