"""Analyse stricte des clés de synchronisation et métadonnées de PR.

Convention locale : la ponctuation exacte de la ligne de métadonnées de PR
(``<!-- github-sync:pr;base=...;head=...;state=...;sha=... -->``) est une
convention propre à ce dépôt. Les champs (base, branche source, état, commit
de tête) proviennent de l'exploitant, mais la ponctuation exacte n'a pas été
relue sur un exemple réel.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Literal


SYNC_BOT_AUTHOR = "github-sync"

IssueItemType = Literal["issue", "pull-request"]
CommentKind = Literal["comment", "review-comment"]
PullRequestState = Literal["open", "closed", "merged"]

_LOGIN_PATTERN = r"[A-Za-z0-9][A-Za-z0-9_-]*(?:\[bot\])?"
_BRANCH_PATTERN = r"[^\s;<>]+"

_ISSUE_SYNC_KEY_RE = re.compile(
    rf"^<!-- github-sync:issue=(?P<issue>[1-9][0-9]*);"
    rf"type=(?P<type>issue|pull-request);"
    rf"author=(?P<author>{_LOGIN_PATTERN}) -->$"
)

_COMMENT_SYNC_KEY_RE = re.compile(
    rf"^<!-- github-sync:comment=(?P<comment>[1-9][0-9]*);"
    rf"kind=(?P<kind>comment|review-comment);"
    rf"issue=(?P<issue>[1-9][0-9]*);"
    rf"author=(?P<author>{_LOGIN_PATTERN}) -->$"
)

_PR_METADATA_RE = re.compile(
    rf"^<!-- github-sync:pr;"
    rf"base=(?P<base>{_BRANCH_PATTERN});"
    rf"head=(?P<head>{_BRANCH_PATTERN});"
    rf"state=(?P<state>open|closed|merged);"
    rf"sha=(?P<sha>[0-9a-fA-F]{{40}}) -->$"
)


@dataclass(frozen=True)
class IssueSyncKey:
    """Clé de synchronisation lue en première ligne d'une issue."""

    issue_number: int
    item_type: IssueItemType
    author: str
    raw: str


@dataclass(frozen=True)
class CommentSyncKey:
    """Clé de synchronisation lue en première ligne d'un commentaire."""

    comment_id: int
    kind: CommentKind
    issue_number: int
    author: str
    raw: str


@dataclass(frozen=True)
class PullRequestMetadata:
    """Métadonnées d'une pull request reflétée en issue sur la forge de secours.

    Convention locale de ce dépôt pour la ponctuation exacte de la ligne.
    """

    base: str
    head: str
    state: PullRequestState
    sha: str
    raw: str


def _first_line(body: str) -> str | None:
    if not body:
        return None
    lines = body.splitlines()
    if not lines:
        return None
    return lines[0]


def parse_issue_sync_key(body: str, *, forge_author: str) -> IssueSyncKey | None:
    """Extrait la clé d'issue si et seulement si l'auteur est ``github-sync``
    et que la clé figure exactement sur la première ligne.
    """
    if forge_author != SYNC_BOT_AUTHOR:
        return None
    first = _first_line(body)
    if first is None:
        return None
    match = _ISSUE_SYNC_KEY_RE.fullmatch(first)
    if match is None:
        return None
    item_type = match.group("type")
    if item_type not in ("issue", "pull-request"):
        return None
    return IssueSyncKey(
        issue_number=int(match.group("issue")),
        item_type=item_type,  # type: ignore[arg-type]
        author=match.group("author"),
        raw=first,
    )


def parse_comment_sync_key(body: str, *, forge_author: str) -> CommentSyncKey | None:
    """Extrait la clé de commentaire si et seulement si l'auteur est
    ``github-sync`` et que la clé figure exactement sur la première ligne.
    """
    if forge_author != SYNC_BOT_AUTHOR:
        return None
    first = _first_line(body)
    if first is None:
        return None
    match = _COMMENT_SYNC_KEY_RE.fullmatch(first)
    if match is None:
        return None
    kind = match.group("kind")
    if kind not in ("comment", "review-comment"):
        return None
    return CommentSyncKey(
        comment_id=int(match.group("comment")),
        kind=kind,  # type: ignore[arg-type]
        issue_number=int(match.group("issue")),
        author=match.group("author"),
        raw=first,
    )


def parse_pr_metadata(body: str, *, forge_author: str) -> PullRequestMetadata | None:
    """Extrait la ligne de métadonnées de PR si l'auteur est ``github-sync``.

    La ligne doit apparaître seule sous la forme exacte (convention locale) :
    ``<!-- github-sync:pr;base=<branche>;head=<branche>;state=open|closed|merged;sha=<40 hex> -->``
    """
    if forge_author != SYNC_BOT_AUTHOR or not body:
        return None
    for line in body.splitlines():
        match = _PR_METADATA_RE.fullmatch(line)
        if match is not None:
            state = match.group("state")
            return PullRequestMetadata(
                base=match.group("base"),
                head=match.group("head"),
                state=state,  # type: ignore[arg-type]
                sha=match.group("sha"),
                raw=line,
            )
    return None
