"""Constats réels avant ``apply`` pour ``brain-lecture promouvoir``.

Cinq codes : ``ci_green``, ``verification_ok``, ``cycle_summary``,
``migrations_listed``, ``recette_ok``. Lecture forge via le même mécanisme
que ``controle``. Aucune écriture. Aucun secret.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Literal

from brain_core.controle import ControleErreur, open_lecture
from brain_core.environnement import CODES
from brain_core.forge.github import GitHubTransport
from brain_core.persistence import (
    ConnectionProtocol,
    MigrationRunner,
    assert_migration_names,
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
    if not sha_ok(sha):
        return frozenset(), _empty_states(), "sha"
    states: ConditionState = {name: False for name in ORDER}
    reader = lecture if lecture is not None else open_lecture(environ, transport)
    if reader is None:
        return frozenset(), states, "illisible"
    try:
        states["ci_green"] = _success(reader, "job", sha)
        states["verification_ok"] = _success(reader, "verification", sha)
        states["recette_ok"] = _success(reader, "recette", sha)
    except ControleErreur as exc:
        return frozenset(), states, _gate_reason(exc.reason)
    states["cycle_summary"] = _summary_ok(summary)
    states["migrations_listed"] = _migrations_ok(connection)
    found = frozenset(name for name, ok in states.items() if ok)
    return found, states, ""


def first_missing(states: ConditionState) -> str:
    """Première condition fausse dans l'ordre documenté, ou chaîne vide."""
    for name in ORDER:
        if not states.get(name, False):
            return name
    return ""


def all_present(codes: frozenset[str]) -> bool:
    return CODES <= codes


def _success(lecture: object, name: str, sha: str) -> bool:
    method = getattr(lecture, name, None)
    if not callable(method):
        raise ControleErreur("illisible")
    try:
        state = method(sha)
    except ControleErreur:
        raise
    except Exception:
        raise ControleErreur("illisible") from None
    return state == "success"


def _summary_ok(summary: Mapping[str, object] | None) -> bool:
    if summary is None or not isinstance(summary, Mapping):
        return False
    if summary.get("kind") != "summary":
        return False
    if "halt_cause" in summary:
        return False
    return True


def _migrations_ok(connection: ConnectionProtocol) -> bool:
    try:
        loaded = load_migrations()
    except MigrationError:
        return False
    if not loaded:
        return False
    expected = tuple(f"{index:04d}" for index in range(1, len(loaded) + 1))
    versions = tuple(item.version for item in loaded)
    if versions != expected:
        return False
    try:
        applied = MigrationRunner(connection, migrations=loaded).applied_versions()
    except Exception as exc:
        if is_connection_error(exc):
            raise
        return False
    for item in loaded:
        if applied.get(item.version) != item.checksum:
            return False
    return True


def _empty_states() -> ConditionState:
    return {name: False for name in ORDER}


def _gate_reason(reason: str) -> Literal["sha", "refus", "jeton", "illisible"]:
    if reason == "refus":
        return "refus"
    if reason == "jeton":
        return "jeton"
    return "illisible"


def migration_names_complete(names: Sequence[object]) -> bool:
    """Exposé pour les essais : paires complètes depuis 0001."""
    try:
        assert_migration_names(names)
    except MigrationError:
        return False
    return True
