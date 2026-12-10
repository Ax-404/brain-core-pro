"""Protocole et modèles de données de la couche forge."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Protocol, runtime_checkable

from brain_core.forge.sync_key import PullRequestMetadata


class ForgeError(Exception):
    """Erreur générique de la couche forge."""


class InvalidPullRequestError(ForgeError, ValueError):
    """Levée lorsqu'une demande de pull request viole les règles de branches."""


class UnsupportedForgeOperationError(ForgeError):
    """Levée lorsqu'une opération n'est pas autorisée sur l'adaptateur ciblé."""


def parse_updated_at(value: object) -> datetime | None:
    """Lit l'instant déjà présent sur l'issue, ou None s'il est absent."""
    if not isinstance(value, str) or not value.strip():
        return None
    text = value.strip().replace("Z", "+00:00")
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return None
    return parsed


def _login(value: object) -> str:
    if isinstance(value, str) and value.strip():
        return value.strip()
    if isinstance(value, Mapping):
        for key in ("login", "username"):
            login = value.get(key)
            if isinstance(login, str) and login.strip():
                return login.strip()
    return ""


def _stamp(login: str, raw_time: object) -> tuple[str, datetime] | None:
    acted_at = parse_updated_at(raw_time)
    if not login or acted_at is None:
        return None
    return (login, acted_at)


def actor_facts(raw: Mapping[str, object]) -> tuple[tuple[str, datetime], ...]:
    """Acteur déjà nommé : ``created_at``, commentaire, ``closed_at`` ou événement."""
    found: list[tuple[str, datetime]] = []
    author = _stamp(_login(raw.get("user")) or _login(raw.get("author")), raw.get("created_at"))
    if author is not None:
        found.append(author)
    closed = _stamp(_login(raw.get("closed_by")), raw.get("closed_at"))
    if closed is not None:
        found.append(closed)
    if raw.get("actor") is not None and raw.get("event") is not None:
        change = _stamp(_login(raw.get("actor")), raw.get("created_at"))
        if change is not None:
            found.append(change)
    comments = raw.get("comments")
    if isinstance(comments, list):
        for item in comments:
            if not isinstance(item, Mapping):
                continue
            comment = _stamp(
                _login(item.get("user")) or _login(item.get("author")),
                item.get("created_at"),
            )
            if comment is not None:
                found.append(comment)
    return tuple(found)


def validate_pull_request_branches(*, head: str, base: str) -> None:
    """Vérifie qu'une pull request cible deux branches valides et distinctes."""
    clean_head = head.strip()
    clean_base = base.strip()
    if not clean_head or not clean_base:
        raise InvalidPullRequestError(
            "Impossible d'ouvrir une pull request : les branches de tête et de base "
            "doivent être renseignées."
        )
    if clean_head == clean_base:
        raise InvalidPullRequestError(
            "Impossible d'ouvrir une pull request : la branche de tête ne peut pas "
            f"être égale à la branche de base ({clean_base!r})."
        )


@dataclass(frozen=True)
class ForgeIssue:
    """Représentation normalisée d'une issue (ou PR reflétée) d'une forge."""

    number: int
    title: str
    body: str
    author: str
    state: str = "open"
    labels: tuple[str, ...] = ()
    is_pull_request: bool = False
    pr_metadata: PullRequestMetadata | None = None
    updated_at: datetime | None = None
    actors: tuple[tuple[str, datetime], ...] = ()
    mission_go_actor: str | None = None


@dataclass(frozen=True)
class ForgeComment:
    """Représentation normalisée d'un commentaire sur une issue."""

    comment_id: int
    issue_number: int
    author: str
    body: str


@dataclass(frozen=True)
class PullRequestResult:
    """Résultat de l'ouverture d'une pull request."""

    number: int
    title: str
    head: str
    base: str
    state: str = "open"


@runtime_checkable
class Forge(Protocol):
    """Port minimal d'accès à une forge.

    Aucune méthode ne permet d'écrire un fichier ou une référence directement
    sur la branche par défaut.
    """

    def list_issues(
        self,
        *,
        state: str = "open",
        labels: Sequence[str] | None = None,
    ) -> list[ForgeIssue]:
        """Liste les issues selon leur état et leurs étiquettes."""
        ...

    def get_issue(self, number: int) -> ForgeIssue:
        """Retourne une issue par son numéro sur cette forge."""
        ...

    def create_issue(
        self,
        *,
        title: str,
        body: str,
        labels: Sequence[str] = (),
    ) -> ForgeIssue:
        """Crée une nouvelle issue."""
        ...

    def add_comment(self, issue_number: int, body: str) -> ForgeComment:
        """Ajoute un commentaire sur une issue existante."""
        ...

    def open_pull_request(
        self,
        *,
        title: str,
        body: str,
        head: str,
        base: str,
    ) -> PullRequestResult:
        """Ouvre une pull request avec ``head != base``."""
        ...
