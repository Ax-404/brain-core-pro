"""Lecture des preuves d'une demande et commentaire après correctif.

Les contrôles et les revues passent par le transport déjà injectable.
Ils sont rendus dans les preuves déjà présentes. L'issue n'est pas fermée,
la demande n'est pas fusionnée et aucune étiquette n'est posée.
Tant que l'action approve est A0, la décision est calculée et add_comment
n'est pas appelé. Si l'interrupteur, la politique ou la lecture est
illisible, aucune écriture. Le harnais ne démarre pas.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass

from brain_core.autonomy import (
    AutonomyLevel,
    AutonomyPolicy,
    Interrupteur,
    InvalidAutonomyError,
    ReferencedProof,
    interrupteur_level,
    lowest_level,
    parse_policy,
)
from brain_core.contracts import (
    ClosureDecision,
    ClosureProof,
    IssueRef,
    PullRequestRef,
    VerificationEvidence,
    VerificationOutcome,
    evaluate_closure_proof,
)
from brain_core.forge.github import GitHubForge
from brain_core.forge.ports import ForgeError


MARKER = "marqueur: brain-correctif"
_SHA_LENGTH = 40

_CHECK_PASSED = frozenset({"success"})
_CHECK_FAILED = frozenset(
    {
        "failure",
        "timed_out",
        "cancelled",
        "canceled",
        "action_required",
        "stale",
        "startup_failure",
        "error",
    }
)
_CHECK_PENDING = frozenset({"queued", "in_progress", "pending", "waiting", "requested"})
_CHECK_SKIPPED = frozenset({"skipped", "neutral"})
_REVIEW_SUMMARIES = {
    "APPROVED": "Revue approuvée.",
    "CHANGES_REQUESTED": "Revue demandant un correctif.",
    "COMMENTED": "Revue commentée.",
    "DISMISSED": "Revue écartée.",
    "PENDING": "Revue en attente.",
}


@dataclass(frozen=True)
class FixCommentDecision:
    """Décision calculée. commented n'est vrai qu'après un seul add_comment."""

    readable: bool
    calculated: bool
    commented: bool
    verifications: tuple[VerificationEvidence, ...] = ()
    reviews: tuple[ReferencedProof, ...] = ()
    closure: ClosureDecision | None = None
    body: str = ""

    def __post_init__(self) -> None:
        if type(self.readable) is not bool or type(self.calculated) is not bool:
            raise ForgeError("La décision de commentaire est invalide.")
        if type(self.commented) is not bool:
            raise ForgeError("La décision de commentaire est invalide.")
        if self.commented and MARKER not in self.body:
            raise ForgeError("Le commentaire après correctif porte un marqueur.")
        if self.closure is not None and self.closure.closes_automatically is not False:
            raise ForgeError("La lecture des preuves ne ferme pas l'issue.")


def prepare_fix_comment(
    forge: GitHubForge,
    *,
    pull_number: int,
    commit_sha: str,
    issue_number: int,
    policy: AutonomyPolicy | str,
    interrupteur: Interrupteur | None = None,
) -> FixCommentDecision:
    """Lit les preuves, calcule le commentaire, et n'écrit qu'hors A0."""
    parsed = _read_policy(policy)
    if parsed is None or not _identifiers_ok(pull_number, commit_sha, issue_number):
        return _silent()
    if not isinstance(forge, GitHubForge):
        return _silent()
    breaker = interrupteur if interrupteur is not None else Interrupteur()
    try:
        ceiling = lowest_level(parsed.level_for("approve"), interrupteur_level(breaker))
    except InvalidAutonomyError:
        return _silent()
    try:
        verifications = _verifications(forge.read_check_runs(commit_sha))
        reviews = _reviews(forge.read_reviews(pull_number))
        comments = _comment_bodies(forge.read_comments(issue_number))
    except (ForgeError, TypeError, ValueError):
        return _silent()
    if verifications is None or reviews is None or comments is None:
        return _silent()
    repository = f"{forge._owner}/{forge._repo}"  # noqa: SLF001
    proof = ClosureProof(
        issue=IssueRef(repository=repository, number=issue_number),
        verifications=verifications,
        summary="Contrôles relus après correctif.",
        pull_request=PullRequestRef(repository=repository, number=pull_number),
        commit_sha=commit_sha,
    )
    closure = evaluate_closure_proof(proof)
    body = _comment_body(verifications, reviews)
    if _has_marker(comments) or ceiling is not AutonomyLevel.A2:
        return FixCommentDecision(
            readable=True,
            calculated=True,
            commented=False,
            verifications=verifications,
            reviews=reviews,
            closure=closure,
            body=body,
        )
    try:
        forge.add_comment(issue_number, body)
    except ForgeError:
        return FixCommentDecision(
            readable=True,
            calculated=True,
            commented=False,
            verifications=verifications,
            reviews=reviews,
            closure=closure,
            body=body,
        )
    return FixCommentDecision(
        readable=True,
        calculated=True,
        commented=True,
        verifications=verifications,
        reviews=reviews,
        closure=closure,
        body=body,
    )


def _silent() -> FixCommentDecision:
    return FixCommentDecision(readable=False, calculated=False, commented=False)


def _read_policy(policy: AutonomyPolicy | str) -> AutonomyPolicy | None:
    if isinstance(policy, AutonomyPolicy):
        return policy
    if not isinstance(policy, str):
        return None
    try:
        return parse_policy(policy)
    except InvalidAutonomyError:
        return None


def _identifiers_ok(pull_number: int, commit_sha: str, issue_number: int) -> bool:
    if type(pull_number) is not int or pull_number <= 0:
        return False
    if type(issue_number) is not int or issue_number <= 0:
        return False
    return (
        isinstance(commit_sha, str)
        and len(commit_sha) == _SHA_LENGTH
        and all(character in "0123456789abcdef" for character in commit_sha)
    )


def _verifications(payload: object) -> tuple[VerificationEvidence, ...] | None:
    if not isinstance(payload, Mapping) or "check_runs" not in payload:
        return None
    runs = payload.get("check_runs")
    if not isinstance(runs, list):
        return None
    built: list[VerificationEvidence] = []
    for item in runs:
        evidence = _one_check(item)
        if evidence is None:
            return None
        built.append(evidence)
    return tuple(built)


def _one_check(item: object) -> VerificationEvidence | None:
    if not isinstance(item, Mapping):
        return None
    name = item.get("name")
    identifier = item.get("id")
    if not isinstance(name, str) or not name.strip() or "://" in name:
        return None
    if type(identifier) is not int or identifier <= 0:
        return None
    outcome = _check_outcome(item.get("status"), item.get("conclusion"))
    if outcome is None:
        return None
    return VerificationEvidence(
        check_name=name,
        outcome=outcome,
        summary=_check_summary(outcome),
        reference=f"controle-{identifier}",
    )


def _check_outcome(status: object, conclusion: object) -> VerificationOutcome | None:
    conclusion_text = "" if conclusion is None else conclusion
    status_text = "" if status is None else status
    if not isinstance(conclusion_text, str) or not isinstance(status_text, str):
        return None
    conclusion_name = conclusion_text.strip().lower()
    status_name = status_text.strip().lower()
    if conclusion_name in _CHECK_PASSED:
        return VerificationOutcome.PASSED
    if conclusion_name in _CHECK_FAILED or status_name in _CHECK_FAILED:
        return VerificationOutcome.FAILED
    if conclusion_name in _CHECK_SKIPPED:
        return VerificationOutcome.SKIPPED
    if status_name in _CHECK_PENDING or conclusion_name in _CHECK_PENDING:
        return VerificationOutcome.PENDING
    return None


def _check_summary(outcome: VerificationOutcome) -> str:
    if outcome is VerificationOutcome.PASSED:
        return "Contrôle réussi."
    if outcome is VerificationOutcome.FAILED:
        return "Contrôle en échec."
    if outcome is VerificationOutcome.SKIPPED:
        return "Contrôle écarté."
    return "Contrôle en attente."


def _reviews(payload: object) -> tuple[ReferencedProof, ...] | None:
    if isinstance(payload, Mapping) and "status" in payload:
        return None
    if not isinstance(payload, list):
        return None
    built: list[ReferencedProof] = []
    for item in payload:
        proof = _one_review(item)
        if proof is None:
            return None
        built.append(proof)
    return tuple(built)


def _one_review(item: object) -> ReferencedProof | None:
    if not isinstance(item, Mapping):
        return None
    identifier = item.get("id")
    state = item.get("state")
    if type(identifier) is not int or identifier <= 0 or not isinstance(state, str):
        return None
    summary = _REVIEW_SUMMARIES.get(state)
    if summary is None:
        return None
    return ReferencedProof(reference=f"revue-{identifier}", kind="revue", summary=summary)


def _comment_bodies(payload: object) -> tuple[str, ...] | None:
    if isinstance(payload, Mapping) and "status" in payload:
        return None
    if not isinstance(payload, list):
        return None
    bodies: list[str] = []
    for item in payload:
        if not isinstance(item, Mapping) or not isinstance(item.get("body"), str):
            return None
        bodies.append(str(item["body"]))
    return tuple(bodies)


def _has_marker(comments: tuple[str, ...]) -> bool:
    return any(MARKER in body for body in comments)


def _comment_body(
    verifications: tuple[VerificationEvidence, ...],
    reviews: tuple[ReferencedProof, ...],
) -> str:
    lines = [MARKER, "Contrôles relus après correctif."]
    lines.extend(f"{item.check_name} : {item.outcome.value}" for item in verifications)
    lines.append("Revues relues après correctif.")
    lines.extend(item.summary for item in reviews)
    return "\n".join(lines)
