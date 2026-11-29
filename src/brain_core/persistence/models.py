"""Modèles persistés dans la base PostgreSQL dédiée de brain-core-pro."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
import re
from typing import Literal

from brain_core.persistence.errors import InvalidPersistenceDataError


VALID_FORGES = frozenset({"github", "gitea"})
VALID_ISSUE_STATES = frozenset({"open", "closed"})
VALID_PR_STATES = frozenset({"open", "closed", "merged"})
VALID_EXECUTION_STATUSES = frozenset({"noop", "succeeded", "failed", "skipped"})
VALID_VERIFICATION_OUTCOMES = frozenset({"passed", "failed", "pending", "skipped"})
_SHA40_RE = re.compile(r"^[0-9a-f]{40}$")


def require_non_empty_str(value: object, *, field_name: str) -> str:
    """Vérifie qu'un champ est une chaîne non vide."""
    if not isinstance(value, str) or not value.strip():
        raise InvalidPersistenceDataError(
            f"Le champ {field_name!r} doit être une chaîne non vide."
        )
    return value


def require_positive_int(value: object, *, field_name: str) -> int:
    """Vérifie qu'un champ est un entier strictement positif (hors booléen)."""
    if type(value) is not int or value <= 0:
        raise InvalidPersistenceDataError(
            f"Le champ {field_name!r} doit être un entier strictement positif."
        )
    return value


def require_strict_bool(value: object, *, field_name: str) -> bool:
    """Vérifie qu'un champ est un booléen strict."""
    if type(value) is not bool:
        raise InvalidPersistenceDataError(
            f"Le champ {field_name!r} doit être un booléen strict."
        )
    return value


def require_choice(
    value: object,
    *,
    allowed: frozenset[str],
    field_name: str,
) -> str:
    """Vérifie qu'une chaîne appartient à un ensemble fermé de valeurs."""
    if not isinstance(value, str) or value not in allowed:
        choices = ", ".join(sorted(allowed))
        raise InvalidPersistenceDataError(
            f"Le champ {field_name!r} doit appartenir à {{{choices}}}."
        )
    return value


def require_optional_sha40(value: object, *, field_name: str) -> str | None:
    """Vérifie qu'un empreinte de commit optionnelle comporte 40 caractères hexadécimaux."""
    if value is None:
        return None
    if not isinstance(value, str) or not _SHA40_RE.fullmatch(value):
        raise InvalidPersistenceDataError(
            f"Le champ {field_name!r} doit être un SHA hexadécimal de 40 caractères en minuscules."
        )
    return value


def require_distinct_branches(
    *,
    head_branch: str,
    base_branch: str,
    head_field: str = "head_branch",
    base_field: str = "base_branch",
) -> None:
    """Vérifie que deux noms de branches sont renseignés et distincts."""
    clean_head = require_non_empty_str(head_branch, field_name=head_field).strip()
    clean_base = require_non_empty_str(base_branch, field_name=base_field).strip()
    if clean_head == clean_base:
        raise InvalidPersistenceDataError(
            f"Les branches {head_field!r} et {base_field!r} doivent être distinctes."
        )


def require_str_tuple(value: object, *, field_name: str) -> tuple[str, ...]:
    """Vérifie qu'un champ est un tuple de chaînes."""
    if not isinstance(value, tuple) or not all(isinstance(item, str) for item in value):
        raise InvalidPersistenceDataError(
            f"Le champ {field_name!r} doit être un tuple de chaînes."
        )
    return value


def _require_optional_datetime(value: object, *, field_name: str) -> None:
    if value is not None and not isinstance(value, datetime):
        raise InvalidPersistenceDataError(
            f"Le champ {field_name!r} doit être un datetime ou None."
        )


@dataclass(frozen=True)
class TrackedIssueRecord:
    """Enregistrement persisté d'une issue suivie sur une forge."""

    id: int
    forge: str
    repository: str
    issue_number: int
    title: str
    body: str
    author: str
    state: str = "open"
    labels: tuple[str, ...] = ()
    is_pull_request: bool = False
    sync_issue_number: int | None = None
    url: str | None = None
    created_at: datetime | None = None
    updated_at: datetime | None = None

    def __post_init__(self) -> None:
        require_positive_int(self.id, field_name="id")
        require_choice(self.forge, allowed=VALID_FORGES, field_name="forge")
        require_non_empty_str(self.repository, field_name="repository")
        require_positive_int(self.issue_number, field_name="issue_number")
        if not isinstance(self.title, str):
            raise InvalidPersistenceDataError("Le champ 'title' doit être une chaîne.")
        if not isinstance(self.body, str):
            raise InvalidPersistenceDataError("Le champ 'body' doit être une chaîne.")
        require_non_empty_str(self.author, field_name="author")
        require_choice(self.state, allowed=VALID_ISSUE_STATES, field_name="state")
        require_str_tuple(self.labels, field_name="labels")
        require_strict_bool(self.is_pull_request, field_name="is_pull_request")
        if self.sync_issue_number is not None:
            require_positive_int(
                self.sync_issue_number,
                field_name="sync_issue_number",
            )
        if self.url is not None:
            require_non_empty_str(self.url, field_name="url")
        _require_optional_datetime(self.created_at, field_name="created_at")
        _require_optional_datetime(self.updated_at, field_name="updated_at")


@dataclass(frozen=True)
class TrackedPullRequestRecord:
    """Enregistrement persisté d'une pull request (distincte des issues)."""

    id: int
    forge: str
    repository: str
    pr_number: int
    title: str
    head_branch: str
    base_branch: str
    state: str = "open"
    issue_id: int | None = None
    head_sha: str | None = None
    url: str | None = None
    created_at: datetime | None = None
    updated_at: datetime | None = None

    def __post_init__(self) -> None:
        require_positive_int(self.id, field_name="id")
        require_choice(self.forge, allowed=VALID_FORGES, field_name="forge")
        require_non_empty_str(self.repository, field_name="repository")
        require_positive_int(self.pr_number, field_name="pr_number")
        if not isinstance(self.title, str):
            raise InvalidPersistenceDataError("Le champ 'title' doit être une chaîne.")
        require_distinct_branches(
            head_branch=self.head_branch,
            base_branch=self.base_branch,
        )
        require_choice(self.state, allowed=VALID_PR_STATES, field_name="state")
        if self.issue_id is not None:
            require_positive_int(self.issue_id, field_name="issue_id")
        require_optional_sha40(self.head_sha, field_name="head_sha")
        if self.url is not None:
            require_non_empty_str(self.url, field_name="url")
        _require_optional_datetime(self.created_at, field_name="created_at")
        _require_optional_datetime(self.updated_at, field_name="updated_at")


@dataclass(frozen=True)
class VerificationEvidenceRecord:
    """Enregistrement persisté d'une preuve de vérification rattachée à un run."""

    id: int
    execution_run_id: int
    check_name: str
    outcome: str
    summary: str
    reference: str | None = None
    recorded_at: datetime | None = None

    def __post_init__(self) -> None:
        require_positive_int(self.id, field_name="id")
        require_positive_int(self.execution_run_id, field_name="execution_run_id")
        require_non_empty_str(self.check_name, field_name="check_name")
        require_choice(
            self.outcome,
            allowed=VALID_VERIFICATION_OUTCOMES,
            field_name="outcome",
        )
        require_non_empty_str(self.summary, field_name="summary")
        if self.reference is not None:
            require_non_empty_str(self.reference, field_name="reference")
        _require_optional_datetime(self.recorded_at, field_name="recorded_at")


@dataclass(frozen=True)
class VerificationEvidenceInput:
    """Entrée validée permettant d'enregistrer une vérification avec un run."""

    check_name: str
    outcome: str
    summary: str
    reference: str | None = None

    def __post_init__(self) -> None:
        require_non_empty_str(self.check_name, field_name="check_name")
        require_choice(
            self.outcome,
            allowed=VALID_VERIFICATION_OUTCOMES,
            field_name="outcome",
        )
        require_non_empty_str(self.summary, field_name="summary")
        if self.reference is not None:
            require_non_empty_str(self.reference, field_name="reference")


@dataclass(frozen=True)
class ExecutionRunRecord:
    """Enregistrement persisté d'une exécution d'adaptateur."""

    id: int
    issue_id: int
    adapter_name: str
    branch: str
    base_branch: str
    status: str
    executed: bool
    summary: str
    pull_request_id: int | None = None
    reference_url: str | None = None
    created_at: datetime | None = None
    verifications: tuple[VerificationEvidenceRecord, ...] = ()

    def __post_init__(self) -> None:
        require_positive_int(self.id, field_name="id")
        require_positive_int(self.issue_id, field_name="issue_id")
        require_non_empty_str(self.adapter_name, field_name="adapter_name")
        require_distinct_branches(
            head_branch=self.branch,
            base_branch=self.base_branch,
            head_field="branch",
            base_field="base_branch",
        )
        require_choice(
            self.status,
            allowed=VALID_EXECUTION_STATUSES,
            field_name="status",
        )
        require_strict_bool(self.executed, field_name="executed")
        require_non_empty_str(self.summary, field_name="summary")
        if self.pull_request_id is not None:
            require_positive_int(self.pull_request_id, field_name="pull_request_id")
        if self.reference_url is not None:
            require_non_empty_str(self.reference_url, field_name="reference_url")
        _require_optional_datetime(self.created_at, field_name="created_at")
        if not isinstance(self.verifications, tuple) or not all(
            isinstance(item, VerificationEvidenceRecord) for item in self.verifications
        ):
            raise InvalidPersistenceDataError(
                "Le champ 'verifications' doit être un tuple de VerificationEvidenceRecord."
            )


@dataclass(frozen=True)
class ClosureProofRecord:
    """Enregistrement persisté d'une preuve de clôture, sans fermeture automatique."""

    id: int
    issue_id: int
    summary: str
    valid: bool
    closes_automatically: Literal[False] = False
    pull_request_id: int | None = None
    commit_sha: str | None = None
    reasons: tuple[str, ...] = ()
    recorded_at: datetime | None = None

    def __post_init__(self) -> None:
        require_positive_int(self.id, field_name="id")
        require_positive_int(self.issue_id, field_name="issue_id")
        require_non_empty_str(self.summary, field_name="summary")
        require_strict_bool(self.valid, field_name="valid")
        if self.closes_automatically is not False:
            raise InvalidPersistenceDataError(
                "Une preuve de clôture persistée ne peut jamais fermer automatiquement une issue."
            )
        if self.pull_request_id is not None:
            require_positive_int(self.pull_request_id, field_name="pull_request_id")
        require_optional_sha40(self.commit_sha, field_name="commit_sha")
        require_str_tuple(self.reasons, field_name="reasons")
        _require_optional_datetime(self.recorded_at, field_name="recorded_at")
