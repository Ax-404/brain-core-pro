"""Planification et application du retour depuis la forge de secours.

Le retour :
- ignore les issues et pull requests déjà présentes sur GitHub (clé
  ``github-sync`` fiable en première ligne) pour éviter les doublons ;
- ouvre une pull request uniquement pour les issues-PR ouvertes du secours sans
  clé fiable (étiquette ``github/pull-request``, métadonnées valides,
  ``head != base``) et pour les ``commit_proposals`` explicites ;
- recrée uniquement les issues ouvertes nées sur le secours (sans clé fiable et
  sans être une PR), sans inventer de numéro GitHub.

Aucune action d'écriture directe sur la branche par défaut n'est générée ni
exécutée.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass

from brain_core.forge.gitea import BACKUP_PR_LABEL
from brain_core.forge.mapping import map_backup_issue_to_github_number
from brain_core.forge.ports import (
    Forge,
    ForgeIssue,
    PullRequestResult,
    validate_pull_request_branches,
)


@dataclass(frozen=True)
class CommitProposal:
    """Proposition d'un commit réalisé sur le secours à soumettre en pull request."""

    title: str
    body: str
    head: str
    base: str
    commit_sha: str | None = None


@dataclass(frozen=True)
class SkippedExistingIssue:
    """Élément du secours ignoré car déjà présent sur GitHub via une clé fiable."""

    backup_number: int
    github_issue_number: int
    title: str


@dataclass(frozen=True)
class RecreateIssueAction:
    """Action de recréation d'une issue née sur le secours, sans numéro GitHub inventé."""

    title: str
    body: str
    labels: tuple[str, ...] = ()


@dataclass(frozen=True)
class OpenPullRequestAction:
    """Action d'ouverture d'une pull request sur deux branches distinctes."""

    title: str
    body: str
    head: str
    base: str
    commit_sha: str | None = None

    def __post_init__(self) -> None:
        validate_pull_request_branches(head=self.head, base=self.base)


@dataclass(frozen=True)
class ReturnPlan:
    """Plan purement descriptif du retour depuis la forge de secours."""

    recreate_issues: tuple[RecreateIssueAction, ...] = ()
    open_pull_requests: tuple[OpenPullRequestAction, ...] = ()
    skipped_existing_issues: tuple[SkippedExistingIssue, ...] = ()


@dataclass(frozen=True)
class ReturnExecutionResult:
    """Résultat de l'application d'un plan de retour sur le port ``Forge``."""

    created_issues: tuple[ForgeIssue, ...] = ()
    opened_pull_requests: tuple[PullRequestResult, ...] = ()


def build_return_plan(
    backup_issues: Iterable[ForgeIssue],
    *,
    commit_proposals: Iterable[CommitProposal] = (),
) -> ReturnPlan:
    """Construit un ``ReturnPlan`` à partir d'issues du secours déjà interprétées.

    - Tout élément portant une clé ``github-sync`` fiable (issue ou pull
      request) est compté dans ``skipped_existing_issues`` sans recréation ni
      réouverture de PR.
    - Une issue de secours ouverte sans clé fiable, portant l'étiquette
      ``github/pull-request`` et des métadonnées PR valides en état ``open``,
      devient une ``OpenPullRequestAction`` (refusée si ``head == base``).
      Les PR en état ``closed`` ou ``merged`` ne sont pas rouvertes.
    - Les issues ouvertes sans clé fiable et sans être une PR deviennent des
      ``RecreateIssueAction`` sans inventer de numéro GitHub.
    - Les ``commit_proposals`` explicites deviennent des
      ``OpenPullRequestAction`` (refusées si ``head == base``).
    """
    issue_actions: list[RecreateIssueAction] = []
    pr_actions: list[OpenPullRequestAction] = []
    skipped_issues: list[SkippedExistingIssue] = []

    for issue in backup_issues:
        github_number = map_backup_issue_to_github_number(issue)
        if github_number is not None:
            skipped_issues.append(
                SkippedExistingIssue(
                    backup_number=issue.number,
                    github_issue_number=github_number,
                    title=issue.title,
                )
            )
            continue

        if issue.is_pull_request and issue.pr_metadata is not None:
            if (
                BACKUP_PR_LABEL in issue.labels
                and issue.state == "open"
                and issue.pr_metadata.state == "open"
            ):
                pr_actions.append(
                    OpenPullRequestAction(
                        title=issue.title,
                        body=issue.body,
                        head=issue.pr_metadata.head,
                        base=issue.pr_metadata.base,
                        commit_sha=issue.pr_metadata.sha,
                    )
                )
            continue

        if issue.state == "open":
            issue_actions.append(
                RecreateIssueAction(
                    title=issue.title,
                    body=issue.body,
                    labels=issue.labels,
                )
            )

    for proposal in commit_proposals:
        pr_actions.append(
            OpenPullRequestAction(
                title=proposal.title,
                body=proposal.body,
                head=proposal.head,
                base=proposal.base,
                commit_sha=proposal.commit_sha,
            )
        )

    return ReturnPlan(
        recreate_issues=tuple(issue_actions),
        open_pull_requests=tuple(pr_actions),
        skipped_existing_issues=tuple(skipped_issues),
    )


def apply_return_plan(forge: Forge, plan: ReturnPlan) -> ReturnExecutionResult:
    """Exécute un ``ReturnPlan`` en n'appelant que ``create_issue`` et
    ``open_pull_request`` sur le port ``Forge``.
    """
    created_issues = tuple(
        forge.create_issue(
            title=action.title,
            body=action.body,
            labels=action.labels,
        )
        for action in plan.recreate_issues
    )
    opened_pull_requests: list[PullRequestResult] = []
    for action in plan.open_pull_requests:
        validate_pull_request_branches(head=action.head, base=action.base)
        opened_pull_requests.append(
            forge.open_pull_request(
                title=action.title,
                body=action.body,
                head=action.head,
                base=action.base,
            )
        )
    return ReturnExecutionResult(
        created_issues=created_issues,
        opened_pull_requests=tuple(opened_pull_requests),
    )
