"""Port de harnais : démarrer, interroger, annuler.

Le domaine connaît un runtime, une tâche, une autorisation et un résultat.
Il ne nomme ni outil, ni machine, ni hôte.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum

from brain_core.harnais.errors import HarnessRefusedError


class RuntimeStatus(StrEnum):
    """État d'un runtime, sans modèle et sans hôte."""

    SUCCEEDED = "succeeded"
    FAILED = "failed"
    RUNNING = "running"
    CANCELLED = "cancelled"


@dataclass(frozen=True)
class Authorization:
    """Autorisation injectée. Sa représentation ne montre pas le jeton."""

    token: str

    def __post_init__(self) -> None:
        if not isinstance(self.token, str) or not self.token.strip():
            raise HarnessRefusedError()

    def __repr__(self) -> str:
        return "Authorization(token='***')"


@dataclass(frozen=True)
class AuthorRoute:
    """Demande de modèle pour l'auteur. Elle ne sort pas du transport."""

    profile: str
    context: str | None = None
    effort: str | None = None
    fast_mode: bool | None = None

    def __post_init__(self) -> None:
        if self.profile == "default":
            if (
                self.context is not None
                or self.effort is not None
                or self.fast_mode is not None
            ):
                raise HarnessRefusedError()
            return
        if (
            self.profile == "grok-4.7"
            and self.context == "256k"
            and self.effort == "high"
            and self.fast_mode is False
        ):
            return
        raise HarnessRefusedError()


@dataclass(frozen=True)
class AuthorAssignment:
    """Tâche de l'auteur. Le texte d'issue n'y choisit pas le modèle."""

    route: AuthorRoute

    def __post_init__(self) -> None:
        if not isinstance(self.route, AuthorRoute):
            raise HarnessRefusedError()

    @property
    def role(self) -> str:
        return "auteur"


@dataclass(frozen=True)
class ReviewerAssignment:
    """Tâche du relecteur. Elle ne porte pas de modèle."""

    @property
    def role(self) -> str:
        return "relecteur"


@dataclass(frozen=True)
class Task:
    """Tâche remise au runtime. Le titre et le corps restent des données."""

    harness_id: str
    issue_number: int
    branch: str
    base_branch: str
    title: str
    body: str
    author: AuthorAssignment
    reviewer: ReviewerAssignment

    def __post_init__(self) -> None:
        _require_opaque_id(self.harness_id, field_name="harness_id")
        if type(self.issue_number) is not int or self.issue_number <= 0:
            raise HarnessRefusedError()
        if not isinstance(self.branch, str) or not self.branch.strip():
            raise HarnessRefusedError()
        if not isinstance(self.base_branch, str) or not self.base_branch.strip():
            raise HarnessRefusedError()
        if not isinstance(self.title, str) or not isinstance(self.body, str):
            raise HarnessRefusedError()
        if not isinstance(self.author, AuthorAssignment):
            raise HarnessRefusedError()
        if not isinstance(self.reviewer, ReviewerAssignment):
            raise HarnessRefusedError()
        if hasattr(self.reviewer, "route") or hasattr(self.reviewer, "profile"):
            raise HarnessRefusedError()


@dataclass(frozen=True)
class Runtime:
    """Identifiant opaque d'une tâche démarrée."""

    runtime_id: str
    harness_id: str

    def __post_init__(self) -> None:
        _require_opaque_id(self.runtime_id, field_name="runtime_id")
        _require_opaque_id(self.harness_id, field_name="harness_id")


@dataclass(frozen=True)
class HarnessResult:
    """Résultat d'une interrogation ou d'une annulation, sans modèle."""

    runtime_id: str
    status: RuntimeStatus

    def __post_init__(self) -> None:
        _require_opaque_id(self.runtime_id, field_name="runtime_id")
        if not isinstance(self.status, RuntimeStatus):
            raise HarnessRefusedError()


class HarnessPort:
    """Délègue démarrer, interroger et annuler au transport injecté."""

    def __init__(self, transport: object) -> None:
        start = getattr(transport, "start", None)
        query = getattr(transport, "query", None)
        cancel = getattr(transport, "cancel", None)
        if not callable(start) or not callable(query) or not callable(cancel):
            raise HarnessRefusedError()
        self._transport = transport

    def start(self, task: Task, authorization: Authorization) -> Runtime:
        if not isinstance(task, Task) or not isinstance(authorization, Authorization):
            raise HarnessRefusedError()
        try:
            runtime = self._transport.start(task, authorization)  # type: ignore[attr-defined]
        except HarnessRefusedError:
            raise
        except Exception:
            raise HarnessRefusedError() from None
        if not isinstance(runtime, Runtime):
            raise HarnessRefusedError()
        return runtime

    def query(self, runtime: Runtime) -> HarnessResult:
        if not isinstance(runtime, Runtime):
            raise HarnessRefusedError()
        try:
            result = self._transport.query(runtime)  # type: ignore[attr-defined]
        except HarnessRefusedError:
            raise
        except Exception:
            raise HarnessRefusedError() from None
        return _validated_result(result, runtime)

    def cancel(self, runtime: Runtime) -> HarnessResult:
        if not isinstance(runtime, Runtime):
            raise HarnessRefusedError()
        try:
            result = self._transport.cancel(runtime)  # type: ignore[attr-defined]
        except HarnessRefusedError:
            raise
        except Exception:
            raise HarnessRefusedError() from None
        return _validated_result(result, runtime)


def _validated_result(result: object, runtime: Runtime) -> HarnessResult:
    if not isinstance(result, HarnessResult):
        raise HarnessRefusedError()
    if result.runtime_id != runtime.runtime_id:
        raise HarnessRefusedError()
    return result


def _require_opaque_id(value: object, *, field_name: str) -> str:
    del field_name
    if not isinstance(value, str) or not value.strip():
        raise HarnessRefusedError()
    if value != value.strip():
        raise HarnessRefusedError()
    if any(mark in value for mark in ("://", "@", "\\", " ", "\t", "\n")):
        raise HarnessRefusedError()
    if value.startswith("/"):
        raise HarnessRefusedError()
    return value
