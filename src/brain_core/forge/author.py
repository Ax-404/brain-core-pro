"""Filtre d'auteur applicable aux deux forges."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from brain_core.forge.sync_key import parse_comment_sync_key, parse_issue_sync_key


DEFAULT_ALLOWED_AUTHOR = "Ax-404"

ForgeName = Literal["github", "gitea"]
ItemKind = Literal["issue", "comment"]


def resolve_effective_author(
    *,
    forge: str,
    forge_author: str,
    body: str = "",
    item_kind: ItemKind = "issue",
) -> str:
    """Détermine le login d'auteur à comparer avec le filtre.

    - Sur ``github`` : retourne directement l'auteur de la forge.
    - Sur ``gitea`` (secours) : si une clé de synchronisation fiable est
      présente, retourne son champ ``author=`` ; sinon retourne l'auteur de la
      forge de secours.
    """
    if forge == "github":
        return forge_author
    if forge == "gitea":
        if item_kind == "issue":
            issue_key = parse_issue_sync_key(body, forge_author=forge_author)
            if issue_key is not None:
                return issue_key.author
            return forge_author
        if item_kind == "comment":
            comment_key = parse_comment_sync_key(body, forge_author=forge_author)
            if comment_key is not None:
                return comment_key.author
            return forge_author
        raise ValueError(
            f"Type d'élément inconnu pour le filtre d'auteur : {item_kind!r}."
        )
    raise ValueError(
        f"Forge inconnue pour le filtre d'auteur : {forge!r}. "
        "Valeurs attendues : 'github' ou 'gitea'."
    )


def is_author_allowed(
    *,
    forge: str,
    forge_author: str,
    body: str = "",
    item_kind: ItemKind = "issue",
    allowed_author: str = DEFAULT_ALLOWED_AUTHOR,
) -> bool:
    """Indique si l'auteur résolu correspond au login autorisé."""
    if not allowed_author:
        return False
    effective_author = resolve_effective_author(
        forge=forge,
        forge_author=forge_author,
        body=body,
        item_kind=item_kind,
    )
    return effective_author == allowed_author


@dataclass(frozen=True)
class AuthorFilter:
    """Filtre d'auteur configurable avec ``Ax-404`` par défaut."""

    allowed_author: str = DEFAULT_ALLOWED_AUTHOR

    def resolve(
        self,
        *,
        forge: str,
        forge_author: str,
        body: str = "",
        item_kind: ItemKind = "issue",
    ) -> str:
        """Retourne l'auteur effectif selon la forge et la clé éventuelle."""
        return resolve_effective_author(
            forge=forge,
            forge_author=forge_author,
            body=body,
            item_kind=item_kind,
        )

    def is_allowed(
        self,
        *,
        forge: str,
        forge_author: str,
        body: str = "",
        item_kind: ItemKind = "issue",
    ) -> bool:
        """Vérifie si l'auteur est autorisé à déclencher un agent."""
        return is_author_allowed(
            forge=forge,
            forge_author=forge_author,
            body=body,
            item_kind=item_kind,
            allowed_author=self.allowed_author,
        )
