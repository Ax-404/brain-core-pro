"""Adaptateur pur pour la forge de secours (Gitea).

Ce module n'effectue aucun appel réseau : il interprète uniquement des objets
déjà lus. Une pull request côté secours est représentée par une issue portant
l'étiquette ``github/pull-request`` accompagnée d'une ligne de métadonnées PR
valide. Une vraie pull request ne peut pas être créée sur un miroir.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from typing import Any

from brain_core.forge.ports import (
    ForgeComment,
    ForgeError,
    ForgeIssue,
    PullRequestResult,
    UnsupportedForgeOperationError,
    actor_facts,
    parse_updated_at,
    validate_pull_request_branches,
)
from brain_core.forge.sync_key import parse_pr_metadata


BACKUP_PR_LABEL = "github/pull-request"


def _extract_author(raw: Mapping[str, Any]) -> str:
    user = raw.get("user")
    if isinstance(user, Mapping):
        login = user.get("login") or user.get("username")
        if isinstance(login, str) and login:
            return login
    author = raw.get("author")
    if isinstance(author, str) and author:
        return author
    raise ForgeError("Objet Gitea invalide : auteur introuvable.")


def _extract_labels(raw: Mapping[str, Any]) -> tuple[str, ...]:
    raw_labels = raw.get("labels") or ()
    labels: list[str] = []
    for item in raw_labels:
        if isinstance(item, str):
            labels.append(item)
        elif isinstance(item, Mapping) and isinstance(item.get("name"), str):
            labels.append(item["name"])
    return tuple(labels)


def interpret_gitea_issue(raw: Mapping[str, Any]) -> ForgeIssue:
    """Interprète un objet issue Gitea déjà lu en ``ForgeIssue``."""
    if "number" not in raw or "title" not in raw:
        raise ForgeError(
            "Objet issue Gitea invalide : les champs 'number' et 'title' sont requis."
        )
    author = _extract_author(raw)
    body = str(raw.get("body") or "")
    labels = _extract_labels(raw)
    pr_metadata = parse_pr_metadata(body, forge_author=author)
    is_pull_request = (BACKUP_PR_LABEL in labels) and (pr_metadata is not None)
    return ForgeIssue(
        number=int(raw["number"]),
        title=str(raw["title"]),
        body=body,
        author=author,
        state=str(raw.get("state") or "open"),
        labels=labels,
        is_pull_request=is_pull_request,
        pr_metadata=pr_metadata if is_pull_request else None,
        updated_at=parse_updated_at(raw.get("updated_at")),
        actors=actor_facts(raw),
    )


def interpret_gitea_comment(
    raw: Mapping[str, Any],
    *,
    issue_number: int,
) -> ForgeComment:
    """Interprète un objet commentaire Gitea déjà lu en ``ForgeComment``."""
    if "id" not in raw:
        raise ForgeError("Objet commentaire Gitea invalide : champ 'id' requis.")
    return ForgeComment(
        comment_id=int(raw["id"]),
        issue_number=issue_number,
        author=_extract_author(raw),
        body=str(raw.get("body") or ""),
    )


class GiteaBackupForge:
    """Adaptateur en mémoire pour des objets Gitea déjà lus, sans réseau."""

    def __init__(
        self,
        *,
        issues: Iterable[Mapping[str, Any]] = (),
        comments: Mapping[int, Iterable[Mapping[str, Any]]] | None = None,
        default_author: str = "backup-local",
    ) -> None:
        self._default_author = default_author
        self._issues: dict[int, ForgeIssue] = {}
        self._comments: dict[int, list[ForgeComment]] = {}
        for raw_issue in issues:
            parsed = interpret_gitea_issue(raw_issue)
            self._issues[parsed.number] = parsed
            self._comments.setdefault(parsed.number, [])
        if comments:
            for issue_number, raw_comments in comments.items():
                self._comments[issue_number] = [
                    interpret_gitea_comment(raw_comment, issue_number=issue_number)
                    for raw_comment in raw_comments
                ]

    def list_issues(
        self,
        *,
        state: str = "open",
        labels: Sequence[str] | None = None,
    ) -> list[ForgeIssue]:
        """Retourne les issues déjà lues correspondant aux filtres."""
        required_labels = set(labels or ())
        results: list[ForgeIssue] = []
        for number in sorted(self._issues):
            issue = self._issues[number]
            if state != "all" and issue.state != state:
                continue
            if required_labels and not required_labels.issubset(issue.labels):
                continue
            results.append(issue)
        return results

    def get_issue(self, number: int) -> ForgeIssue:
        """Retourne une issue interprétée par son numéro local sur le secours."""
        if number not in self._issues:
            raise ForgeError(
                f"Issue introuvable dans les données de secours : #{number}."
            )
        return self._issues[number]

    def create_issue(
        self,
        *,
        title: str,
        body: str,
        labels: Sequence[str] = (),
    ) -> ForgeIssue:
        """Enregistre une issue localement dans les objets en mémoire."""
        next_number = max(self._issues, default=0) + 1
        issue = ForgeIssue(
            number=next_number,
            title=title,
            body=body,
            author=self._default_author,
            state="open",
            labels=tuple(labels),
        )
        self._issues[next_number] = issue
        self._comments.setdefault(next_number, [])
        return issue

    def add_comment(self, issue_number: int, body: str) -> ForgeComment:
        """Ajoute un commentaire en mémoire sur une issue existante."""
        if issue_number not in self._issues:
            raise ForgeError(
                f"Impossible d'ajouter un commentaire : issue #{issue_number} introuvable."
            )
        existing = self._comments.setdefault(issue_number, [])
        next_id = max((c.comment_id for c in existing), default=0) + 1
        comment = ForgeComment(
            comment_id=next_id,
            issue_number=issue_number,
            author=self._default_author,
            body=body,
        )
        existing.append(comment)
        return comment

    def open_pull_request(
        self,
        *,
        title: str,
        body: str,
        head: str,
        base: str,
    ) -> PullRequestResult:
        """Signale qu'une vraie pull request ne peut pas être créée sur un miroir."""
        validate_pull_request_branches(head=head, base=base)
        raise UnsupportedForgeOperationError(
            "Impossible de créer une vraie pull request sur un miroir de secours Gitea."
        )
