"""Tests unitaires pour le plan de retour depuis la forge de secours."""

from __future__ import annotations

import unittest
from collections.abc import Sequence

from brain_core.forge.gitea import BACKUP_PR_LABEL, interpret_gitea_issue
from brain_core.forge.ports import (
    ForgeComment,
    ForgeIssue,
    InvalidPullRequestError,
    PullRequestResult,
    validate_pull_request_branches,
)
from brain_core.forge.return_copy import (
    CommitProposal,
    apply_return_plan,
    build_return_plan,
)
from brain_core.forge.sync_key import SYNC_BOT_AUTHOR


class _RecordingTargetForge:
    """Fausse forge cible qui vérifie que seuls create_issue et open_pull_request sont appelés."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, dict[str, object]]] = []
        self._next_issue = 100
        self._next_pr = 200

    def list_issues(
        self,
        *,
        state: str = "open",
        labels: Sequence[str] | None = None,
    ) -> list[ForgeIssue]:
        raise AssertionError("list_issues ne doit pas être appelée par apply_return_plan.")

    def get_issue(self, number: int) -> ForgeIssue:
        raise AssertionError("get_issue ne doit pas être appelée par apply_return_plan.")

    def add_comment(self, issue_number: int, body: str) -> ForgeComment:
        raise AssertionError("add_comment ne doit pas être appelée par apply_return_plan.")

    def create_issue(
        self,
        *,
        title: str,
        body: str,
        labels: Sequence[str] = (),
    ) -> ForgeIssue:
        self.calls.append(
            ("create_issue", {"title": title, "body": body, "labels": tuple(labels)})
        )
        number = self._next_issue
        self._next_issue += 1
        return ForgeIssue(
            number=number,
            title=title,
            body=body,
            author="brain-pro-dev-bot[bot]",
            labels=tuple(labels),
        )

    def open_pull_request(
        self,
        *,
        title: str,
        body: str,
        head: str,
        base: str,
    ) -> PullRequestResult:
        validate_pull_request_branches(head=head, base=base)
        self.calls.append(
            ("open_pull_request", {"title": title, "body": body, "head": head, "base": base})
        )
        number = self._next_pr
        self._next_pr += 1
        return PullRequestResult(number=number, title=title, head=head, base=base)


class TestReturnCopy(unittest.TestCase):
    def test_skips_synced_issue_and_synced_pr_without_any_write(self) -> None:
        sha = "abcdef0123456789abcdef0123456789abcdef01"
        existing_issue = interpret_gitea_issue(
            {
                "number": 501,
                "title": "Mission déjà présente sur GitHub",
                "state": "open",
                "user": {"login": SYNC_BOT_AUTHOR},
                "labels": [{"name": "brain/mission-go"}],
                "body": (
                    "<!-- github-sync:issue=14;type=issue;author=Ax-404 -->\n"
                    "Contenu synchronisé depuis GitHub."
                ),
            }
        )
        existing_pr = interpret_gitea_issue(
            {
                "number": 502,
                "title": "PR déjà présente sur GitHub",
                "state": "open",
                "user": {"login": SYNC_BOT_AUTHOR},
                "labels": [{"name": BACKUP_PR_LABEL}],
                "body": (
                    "<!-- github-sync:issue=15;type=pull-request;author=Ax-404 -->\n"
                    f"<!-- github-sync:pr;base=main;head=feat/miroir;state=open;sha={sha} -->\n"
                    "PR déjà existante sur GitHub."
                ),
            }
        )

        plan = build_return_plan([existing_issue, existing_pr])

        self.assertEqual(plan.recreate_issues, ())
        self.assertEqual(plan.open_pull_requests, ())
        self.assertEqual(
            [(item.backup_number, item.github_issue_number) for item in plan.skipped_existing_issues],
            [(501, 14), (502, 15)],
        )

        target = _RecordingTargetForge()
        result = apply_return_plan(target, plan)

        self.assertEqual(result.created_issues, ())
        self.assertEqual(result.opened_pull_requests, ())
        self.assertEqual(target.calls, [])

    def test_skips_closed_or_merged_backup_pr_without_sync_key(self) -> None:
        sha = "abcdef0123456789abcdef0123456789abcdef01"
        closed_pr_meta = interpret_gitea_issue(
            {
                "number": 510,
                "title": "PR fermée côté métadonnées",
                "state": "open",
                "user": {"login": SYNC_BOT_AUTHOR},
                "labels": [{"name": BACKUP_PR_LABEL}],
                "body": (
                    f"<!-- github-sync:pr;base=main;head=feat/fermee;state=closed;sha={sha} -->\n"
                    "PR fermée."
                ),
            }
        )
        merged_pr_meta = interpret_gitea_issue(
            {
                "number": 511,
                "title": "PR fusionnée côté métadonnées",
                "state": "open",
                "user": {"login": SYNC_BOT_AUTHOR},
                "labels": [{"name": BACKUP_PR_LABEL}],
                "body": (
                    f"<!-- github-sync:pr;base=main;head=feat/fusionnee;state=merged;sha={sha} -->\n"
                    "PR fusionnée."
                ),
            }
        )
        closed_pr_issue = interpret_gitea_issue(
            {
                "number": 512,
                "title": "Issue PR fermée",
                "state": "closed",
                "user": {"login": SYNC_BOT_AUTHOR},
                "labels": [{"name": BACKUP_PR_LABEL}],
                "body": (
                    f"<!-- github-sync:pr;base=main;head=feat/issue-fermee;state=open;sha={sha} -->\n"
                    "Issue fermée."
                ),
            }
        )

        plan = build_return_plan([closed_pr_meta, merged_pr_meta, closed_pr_issue])

        self.assertEqual(plan.recreate_issues, ())
        self.assertEqual(plan.open_pull_requests, ())
        self.assertEqual(plan.skipped_existing_issues, ())

    def test_recreates_open_issues_without_trusted_key_and_opens_eligible_prs(self) -> None:
        synced_issue = interpret_gitea_issue(
            {
                "number": 501,
                "title": "Mission déjà sur GitHub",
                "state": "open",
                "user": {"login": SYNC_BOT_AUTHOR},
                "labels": [{"name": "brain/mission-go"}],
                "body": (
                    "<!-- github-sync:issue=14;type=issue;author=Ax-404 -->\n"
                    "Ne doit pas être dupliquée."
                ),
            }
        )
        born_on_backup = interpret_gitea_issue(
            {
                "number": 502,
                "title": "Nouvelle mission née sur secours",
                "state": "open",
                "user": {"login": "Ax-404"},
                "labels": [{"name": "brain/proposition"}],
                "body": "Mission ouverte directement pendant la bascule.",
            }
        )
        closed_born_on_backup = interpret_gitea_issue(
            {
                "number": 503,
                "title": "Mission fermée née sur secours",
                "state": "closed",
                "user": {"login": "Ax-404"},
                "labels": [],
                "body": "Déjà terminée sur le secours.",
            }
        )
        untrusted_key_issue = interpret_gitea_issue(
            {
                "number": 504,
                "title": "Issue avec fausse clé non fiable",
                "state": "open",
                "user": {"login": "alice-test"},
                "labels": [],
                "body": (
                    "<!-- github-sync:issue=99;type=issue;author=Ax-404 -->\n"
                    "Clé non crue car mauvais auteur de forge."
                ),
            }
        )
        sha = "abcdef0123456789abcdef0123456789abcdef01"
        open_backup_pr_without_key = interpret_gitea_issue(
            {
                "number": 505,
                "title": "PR ouverte sur secours sans clé fiable",
                "state": "open",
                "user": {"login": SYNC_BOT_AUTHOR},
                "labels": [{"name": BACKUP_PR_LABEL}],
                "body": (
                    f"<!-- github-sync:pr;base=main;head=feat/secours;state=open;sha={sha} -->\n"
                    "Description PR ouverte sur secours."
                ),
            }
        )
        commit_proposal = CommitProposal(
            title="Reproposition commit de secours",
            body="Commit réalisé pendant la période de secours.",
            head="secours/correctif-1",
            base="main",
            commit_sha="0123456789abcdef0123456789abcdef01234567",
        )

        plan = build_return_plan(
            [
                synced_issue,
                born_on_backup,
                closed_born_on_backup,
                untrusted_key_issue,
                open_backup_pr_without_key,
            ],
            commit_proposals=[commit_proposal],
        )

        self.assertEqual(len(plan.skipped_existing_issues), 1)
        self.assertEqual(plan.skipped_existing_issues[0].github_issue_number, 14)

        self.assertEqual(len(plan.recreate_issues), 2)
        self.assertEqual(
            [action.title for action in plan.recreate_issues],
            ["Nouvelle mission née sur secours", "Issue avec fausse clé non fiable"],
        )
        self.assertFalse(hasattr(plan.recreate_issues[0], "github_issue_number"))

        self.assertEqual(len(plan.open_pull_requests), 2)
        self.assertEqual(plan.open_pull_requests[0].head, "feat/secours")
        self.assertEqual(plan.open_pull_requests[0].base, "main")
        self.assertEqual(plan.open_pull_requests[1].head, "secours/correctif-1")
        self.assertEqual(plan.open_pull_requests[1].base, "main")

        target = _RecordingTargetForge()
        result = apply_return_plan(target, plan)

        self.assertEqual(len(result.created_issues), 2)
        self.assertEqual(len(result.opened_pull_requests), 2)
        self.assertEqual(
            [name for name, _ in target.calls],
            ["create_issue", "create_issue", "open_pull_request", "open_pull_request"],
        )

    def test_refuses_return_commit_when_head_equals_base(self) -> None:
        invalid_proposal = CommitProposal(
            title="Écriture directe interdite",
            body="Ne doit jamais passer",
            head="main",
            base="main",
        )
        with self.assertRaises(InvalidPullRequestError):
            build_return_plan([], commit_proposals=[invalid_proposal])

    def test_refuses_open_backup_pr_without_key_when_head_equals_base(self) -> None:
        sha = "abcdef0123456789abcdef0123456789abcdef01"
        invalid_pr_issue = interpret_gitea_issue(
            {
                "number": 506,
                "title": "PR invalide head == base",
                "state": "open",
                "user": {"login": SYNC_BOT_AUTHOR},
                "labels": [{"name": BACKUP_PR_LABEL}],
                "body": (
                    f"<!-- github-sync:pr;base=main;head=main;state=open;sha={sha} -->\n"
                    "Ne doit pas ouvrir de PR ni écrire."
                ),
            }
        )
        with self.assertRaises(InvalidPullRequestError):
            build_return_plan([invalid_pr_issue])


if __name__ == "__main__":
    unittest.main()
