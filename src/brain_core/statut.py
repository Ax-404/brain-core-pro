"""Statut brain-pro-ci/verification sur une demande d'agent et sur main.

Le contexte est fixe. Rien n'est posé tant que les autres contrôles ne sont
pas terminés. Une demande fusionnée, ou déjà réussie, ne relance pas l'issue.
La tête de main marquée est celle qui a été contrôlée.
"""

from __future__ import annotations

import logging
import re
from collections.abc import Sequence
from dataclasses import dataclass

from brain_core.forge.ports import ForgeError

CONTEXT = "brain-pro-ci/verification"
_LOG = logging.getLogger("brain_core.statut")
_ERROR_REASONS = frozenset({"permission", "retry", "unavailable"})
_ATTEMPTS = 3
_SHA = re.compile(r"^[0-9a-f]{40}$")
_MISSION = re.compile(r"^mission/([1-9][0-9]*)$")
_FAILURES = frozenset(
    {"failure", "cancelled", "timed_out", "action_required", "stale", "startup_failure"}
)


@dataclass(frozen=True)
class AgentPull:
    number: int
    sha: str
    head: str
    merged: bool
    state: str = "open"


@dataclass(frozen=True)
class ForeignCheck:
    name: str
    conclusion: str


@dataclass(frozen=True)
class StatusDecision:
    pull: int
    issue: int | None
    sha: str
    decision: str
    reason: str


def issue_of(head: str) -> int | None:
    """Numéro d'issue porté par une branche mission, sinon rien."""
    match = _MISSION.fullmatch(head)
    if match is None:
        return None
    return int(match.group(1))


def closure_of(forge: object) -> dict[int, str]:
    """Issues à ne plus relancer : demande fusionnée ou statut réussi."""
    if not _is_port(forge):
        return {}
    closed: dict[int, str] = {}
    for pull in _pulls(forge):
        _remember(forge, pull, closed)
    return closed


def publish(forge: object) -> tuple[StatusDecision, ...]:
    """Pose, refuse, attend ou échoue, une décision par demande d'agent."""
    if not _is_port(forge):
        return ()
    return tuple(_one(forge, pull) for pull in _pulls(forge))


def publish_main(forge: object) -> tuple[StatusDecision, ...]:
    """Pose le même statut sur le SHA de main qui vient d'être contrôlé."""
    if not _is_port(forge) or not callable(getattr(forge, "main_head", None)):
        return ()
    try:
        sha = _read_main(forge)
    except ForgeError:
        _warn("unavailable")
        return (_tip("", "echec", "unavailable"),)
    try:
        verdict = _verdict_main(_checks(forge, sha))
    except ForgeError:
        _warn("unavailable")
        return (_tip(sha, "echec", "unavailable"),)
    if verdict == "pending":
        return (_tip(sha, "attente", "pending"),)
    _notice(forge, sha)
    posted = _post(forge, AgentPull(0, sha, "main", False), None, verdict)
    if posted.reason in _ERROR_REASONS:
        _warn(posted.reason)
    return (posted,)


def _pulls(forge: object) -> tuple[AgentPull, ...]:
    try:
        result = _call(forge, "agent_pulls")
    except ForgeError:
        return ()
    if not isinstance(result, tuple) or not all(isinstance(item, AgentPull) for item in result):
        return ()
    return tuple(item for item in result if agent_branch(item.head))


def _checks(forge: object, sha: str) -> tuple[ForeignCheck, ...]:
    result = _call(forge, "foreign_checks", sha)
    if not isinstance(result, tuple) or not all(isinstance(item, ForeignCheck) for item in result):
        return ()
    return result


def _state(forge: object, sha: str) -> str | None:
    result = _call(forge, "current_status", sha)
    if result in {"success", "failure", "error", "pending"}:
        return str(result)
    return None


def _put(forge: object, sha: str, state: str) -> str:
    result = _call(forge, "put_status", sha, state)
    if result in {"ok", "permission", "unavailable"}:
        return str(result)
    return "unavailable"


def _call(forge: object, name: str, *args: str) -> object:
    method = getattr(forge, name)
    if not callable(method):
        raise ForgeError("Le client de statut est incomplet.")
    result: object = method(*args)
    return result


def _remember(forge: object, pull: AgentPull, closed: dict[int, str]) -> None:
    issue = issue_of(pull.head)
    if issue is None:
        return
    if pull.merged:
        closed[issue] = "merged"
        return
    if closed.get(issue) == "merged":
        return
    try:
        state = _state(forge, pull.sha)
    except ForgeError:
        return
    if state == "success":
        closed[issue] = "verified"


def _one(forge: object, pull: AgentPull) -> StatusDecision:
    issue = issue_of(pull.head)
    try:
        checks = _checks(forge, pull.sha)
        if pull.number > 0:
            verdict = _verdict_pull(checks)
        else:
            verdict = _verdict(checks)
    except ForgeError:
        return _decision(pull, issue, "echec", "unavailable")
    if verdict == "pending":
        return _decision(pull, issue, "attente", "pending")
    return _post(forge, pull, issue, verdict)


def _verdict_pull(checks: Sequence[ForeignCheck]) -> str:
    return _verdict_named(checks, ("test", "revue-croisee"))


def _verdict_main(checks: Sequence[ForeignCheck]) -> str:
    return _verdict_named(checks, ("test",))


def _verdict_named(checks: Sequence[ForeignCheck], required: tuple[str, ...]) -> str:
    if not required:
        return "failure"
    par_nom: dict[str, list[str]] = {}
    for item in checks:
        par_nom.setdefault(item.name, []).append(item.conclusion)
    pending = False
    for name in required:
        conclusions = par_nom.get(name)
        if not conclusions:
            return "failure"
        for conclusion in conclusions:
            if conclusion == "pending":
                pending = True
            elif conclusion != "success":
                return "failure"
    if pending:
        return "pending"
    return "success"


def _post(forge: object, pull: AgentPull, issue: int | None, verdict: str) -> StatusDecision:
    desired = "success" if verdict == "success" else "failure"
    decision = "pose" if desired == "success" else "echec"
    try:
        current = _state(forge, pull.sha)
    except ForgeError:
        current = None
    if current == desired:
        return _decision(pull, issue, decision, "idempotent")
    for _attempt in range(_ATTEMPTS):
        try:
            result = _put(forge, pull.sha, desired)
        except ForgeError:
            result = "unavailable"
        if result == "ok":
            return _decision(pull, issue, decision, desired)
        if result == "permission":
            return _decision(pull, issue, "refus", "permission")
    return _decision(pull, issue, "echec", "retry")


def _verdict(checks: Sequence[ForeignCheck]) -> str:
    if not checks:
        return "pending"
    if any(item.conclusion == "pending" for item in checks):
        return "pending"
    if any(item.conclusion == "failure" for item in checks):
        return "failure"
    if all(item.conclusion == "success" for item in checks):
        return "success"
    return "pending"


def _decision(pull: AgentPull, issue: int | None, decision: str, reason: str) -> StatusDecision:
    return StatusDecision(
        pull=pull.number,
        issue=issue,
        sha=pull.sha,
        decision=decision,
        reason=reason,
    )


def _read_main(forge: object) -> str:
    found = _call(forge, "main_head")
    if isinstance(found, str) and sha_ok(found):
        return found
    raise ForgeError("La tête de main est illisible.")


def _notice(forge: object, sha: str) -> None:
    """Relit la tête sans jamais remplacer le SHA déjà contrôlé."""
    try:
        latest = _read_main(forge)
    except ForgeError:
        _warn("unavailable")
        return
    if latest != sha:
        _warn("advanced")


def _tip(sha: str, decision: str, reason: str) -> StatusDecision:
    return StatusDecision(pull=0, issue=None, sha=sha, decision=decision, reason=reason)


def _warn(reason: str) -> None:
    _LOG.warning("event=statut reason=%s", reason)


def _is_port(forge: object) -> bool:
    names = ("agent_pulls", "foreign_checks", "current_status", "put_status")
    return all(callable(getattr(forge, name, None)) for name in names)


def agent_branch(ref: str) -> bool:
    """Branche d'agent : mission numérotée ou préfixe cursor."""
    if ref.startswith("cursor/") and "/" not in ref[len("cursor/") :]:
        return bool(ref[len("cursor/") :])
    return _MISSION.fullmatch(ref) is not None


def sha_ok(value: str) -> bool:
    return _SHA.fullmatch(value) is not None


def conclusion_of(status: object, conclusion: object) -> str:
    """Traduit un contrôle étranger en success, failure ou pending."""
    if status != "completed":
        return "pending"
    if conclusion in {"skipped", "unknown"}:
        return "pending"
    if conclusion == "success":
        return "success"
    if isinstance(conclusion, str) and conclusion in _FAILURES:
        return "failure"
    return "pending"
