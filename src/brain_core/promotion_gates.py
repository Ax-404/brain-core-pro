"""Constats réels avant ``apply`` pour ``brain-lecture promouvoir``.

Cinq codes : ``ci_green``, ``verification_ok``, ``cycle_summary``,
``migrations_listed``, ``recette_ok``. Lecture forge via le même mécanisme
que ``controle``. Aucune écriture. Aucun secret.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Literal

from brain_core.controle import ControleErreur, open_lecture
from brain_core.forge.github import GitHubTransport
from brain_core.persistence import (
    ConnectionProtocol,
    MigrationRunner,
    is_connection_error,
    load_migrations,
)
from brain_core.persistence.errors import MigrationError
from brain_core.statut import sha_ok

ORDER: tuple[str, ...] = (
    "ci_green",
    "verification_ok",
    "cycle_summary",
    "migrations_listed",
    "recette_ok",
)
ConditionState = dict[str, bool]
GateResult = tuple[frozenset[str], ConditionState, Literal["", "sha", "refus", "jeton", "illisible"]]


def verify(
    sha: str,
    *,
    connection: ConnectionProtocol,
    environ: Mapping[str, str],
    lecture: object | None = None,
    summary: Mapping[str, object] | None = None,
    transport: GitHubTransport | None = None,
) -> GateResult:
    """Codes réunis, état de chaque condition, et motif d'arrêt lecture."""
    empty = {name: False for name in ORDER}
    if not sha_ok(sha):
        return frozenset(), empty, "sha"
    states: ConditionState = dict(empty)
    reader = lecture if lecture is not None else open_lecture(environ, transport)
    if reader is None:
        return frozenset(), states, "illisible"
    try:
        states["ci_green"] = _success(reader, "job", sha)
        states["verification_ok"] = _success(reader, "verification", sha)
        states["recette_ok"] = _success(reader, "recette", sha)
    except ControleErreur as exc:
        reason = exc.reason if exc.reason in {"refus", "jeton"} else "illisible"
        return frozenset(), states, reason  # type: ignore[return-value]
    states["cycle_summary"] = (
        isinstance(summary, Mapping)
        and summary.get("kind") == "summary"
        and "halt_cause" not in summary
    )
    states["migrations_listed"] = _migrations_ok(connection)
    return frozenset(name for name, ok in states.items() if ok), states, ""


def first_missing(states: ConditionState) -> str:
    """Première condition fausse dans l'ordre documenté, ou chaîne vide."""
    for name in ORDER:
        if not states.get(name, False):
            return name
    return ""


def _success(lecture: object, name: str, sha: str) -> bool:
    method = getattr(lecture, name, None)
    if not callable(method):
        raise ControleErreur("illisible")
    try:
        return method(sha) == "success"
    except ControleErreur:
        raise
    except Exception:
        raise ControleErreur("illisible") from None


def _migrations_ok(connection: ConnectionProtocol) -> bool:
    try:
        loaded = load_migrations()
    except MigrationError:
        return False
    if not loaded:
        return False
    expected = tuple(f"{index:04d}" for index in range(1, len(loaded) + 1))
    if tuple(item.version for item in loaded) != expected:
        return False
    try:
        applied = MigrationRunner(connection, migrations=loaded).applied_versions()
    except Exception as exc:
        if is_connection_error(exc):
            raise
        return False
    return all(applied.get(item.version) == item.checksum for item in loaded)
