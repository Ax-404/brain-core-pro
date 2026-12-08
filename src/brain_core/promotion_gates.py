"""Constats réels avant ``apply`` pour ``brain-lecture promouvoir``.

Cinq codes : ``ci_green``, ``verification_ok``, ``cycle_summary``,
``migrations_listed``, ``recette_ok``. Lecture forge via le même mécanisme
que ``controle``. Aucune écriture. Aucun secret.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Literal

from brain_core.controle import ControleErreur, open_lecture
from brain_core.cycle_journal import read_summary
from brain_core.forge.github import GitHubTransport
from brain_core.persistence import ConnectionProtocol, is_connection_error, load_migrations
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
    observed = read_summary(connection) if summary is None else summary
    states["cycle_summary"] = (
        isinstance(observed, Mapping)
        and observed.get("kind") == "summary"
        and "halt_cause" not in observed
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
        if not _present(connection, "schema_migrations"):
            return False
        rows = _rows(connection, "SELECT version, checksum FROM schema_migrations ORDER BY version")
    except Exception as exc:
        _rollback(connection)
        if is_connection_error(exc):
            raise
        return False
    _rollback(connection)
    applied = {str(row[0]): str(row[1]) for row in rows if isinstance(row, tuple) and len(row) >= 2}
    if set(applied) != set(expected):
        return False
    return all(applied.get(item.version) == item.checksum for item in loaded)


def _present(connection: ConnectionProtocol, name: str) -> bool:
    row = _rows(connection, "SELECT to_regclass(%s)", (name,))
    _rollback(connection)
    return bool(row and row[0] and row[0][0])


def _rows(
    connection: ConnectionProtocol, query: str, params: tuple[str, ...] | None = None,
) -> list[tuple[object, ...]]:
    cursor = connection.cursor()
    try:
        cursor.execute(query, params)
        found = cursor.fetchall()
    finally:
        cursor.close()
    return [row for row in found if isinstance(row, tuple)]


def _rollback(connection: ConnectionProtocol) -> None:
    connection.rollback()
