"""Correspondance d'issues uniquement par clé de synchronisation.

Les numéros d'issues des deux forges divergent et ne sont jamais recopiés
d'une forge à l'autre.
"""

from __future__ import annotations

from typing import Literal

from brain_core.forge.ports import ForgeComment, ForgeIssue
from brain_core.forge.sync_key import parse_comment_sync_key, parse_issue_sync_key


ItemKind = Literal["issue", "comment"]


def find_github_issue_number(
    *,
    body: str,
    forge_author: str,
    item_kind: ItemKind = "issue",
) -> int | None:
    """Retourne le numéro GitHub lu dans la clé fiable, ou ``None``."""
    if item_kind == "issue":
        issue_key = parse_issue_sync_key(body, forge_author=forge_author)
        return issue_key.issue_number if issue_key is not None else None
    if item_kind == "comment":
        comment_key = parse_comment_sync_key(body, forge_author=forge_author)
        return comment_key.issue_number if comment_key is not None else None
    raise ValueError(
        f"Type d'élément inconnu pour la correspondance : {item_kind!r}."
    )


def map_backup_issue_to_github_number(issue: ForgeIssue) -> int | None:
    """Retourne le numéro GitHub correspondant à une issue du secours.

    Le numéro local ``issue.number`` côté secours est délibérément ignoré.
    """
    return find_github_issue_number(
        body=issue.body,
        forge_author=issue.author,
        item_kind="issue",
    )


def map_backup_comment_to_github_issue_number(comment: ForgeComment) -> int | None:
    """Retourne le numéro d'issue GitHub correspondant à un commentaire du secours.

    Le numéro local ``comment.issue_number`` côté secours est délibérément ignoré.
    """
    return find_github_issue_number(
        body=comment.body,
        forge_author=comment.author,
        item_kind="comment",
    )
