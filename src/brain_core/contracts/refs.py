"""Références neutres d'issues et de pull requests.

Les issues et les pull requests sont des types distincts : rien ne suppose
qu'elles partagent une numérotation commune.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from brain_core.contracts.errors import InvalidContractError


def require_non_empty_str(value: object, *, field_name: str) -> str:
    """Vérifie qu'un champ est une chaîne non vide."""
    if not isinstance(value, str) or not value.strip():
        raise InvalidContractError(
            f"Le champ {field_name!r} doit être une chaîne non vide."
        )
    return value


def require_positive_int(value: object, *, field_name: str) -> int:
    """Vérifie qu'un champ est un entier strictement positif (hors booléen)."""
    if type(value) is not int or value <= 0:
        raise InvalidContractError(
            f"Le champ {field_name!r} doit être un entier strictement positif."
        )
    return value


def require_strict_bool(value: object, *, field_name: str) -> bool:
    """Vérifie qu'un champ est un booléen strict."""
    if type(value) is not bool:
        raise InvalidContractError(
            f"Le champ {field_name!r} doit être un booléen strict."
        )
    return value


@dataclass(frozen=True)
class IssueRef:
    """Identifiant neutre d'une issue dans un dépôt."""

    repository: str
    number: int
    url: str | None = None

    def __post_init__(self) -> None:
        require_non_empty_str(self.repository, field_name="repository")
        require_positive_int(self.number, field_name="number")
        if self.url is not None:
            require_non_empty_str(self.url, field_name="url")

    @property
    def kind(self) -> Literal["issue"]:
        return "issue"


@dataclass(frozen=True)
class PullRequestRef:
    """Identifiant neutre d'une pull request dans un dépôt.

    Sa numérotation est indépendante de celle des issues.
    """

    repository: str
    number: int
    url: str | None = None

    def __post_init__(self) -> None:
        require_non_empty_str(self.repository, field_name="repository")
        require_positive_int(self.number, field_name="number")
        if self.url is not None:
            require_non_empty_str(self.url, field_name="url")

    @property
    def kind(self) -> Literal["pull_request"]:
        return "pull_request"
