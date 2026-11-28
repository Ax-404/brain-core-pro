"""Tests unitaires pour le filtre d'auteur et la correspondance par clé."""

from __future__ import annotations

import unittest

from brain_core.forge.author import (
    DEFAULT_ALLOWED_AUTHOR,
    AuthorFilter,
    is_author_allowed,
    resolve_effective_author,
)
from brain_core.forge.mapping import (
    find_github_issue_number,
    map_backup_comment_to_github_issue_number,
    map_backup_issue_to_github_number,
)
from brain_core.forge.ports import ForgeComment, ForgeIssue
from brain_core.forge.sync_key import SYNC_BOT_AUTHOR


class TestAuthorFilter(unittest.TestCase):
    def test_github_allows_default_ax_404_and_rejects_others(self) -> None:
        self.assertEqual(DEFAULT_ALLOWED_AUTHOR, "Ax-404")
        self.assertTrue(is_author_allowed(forge="github", forge_author="Ax-404"))
        self.assertFalse(is_author_allowed(forge="github", forge_author="alice-test"))

    def test_github_configurable_allowed_author(self) -> None:
        author_filter = AuthorFilter(allowed_author="alice-test")
        self.assertTrue(author_filter.is_allowed(forge="github", forge_author="alice-test"))
        self.assertFalse(author_filter.is_allowed(forge="github", forge_author="Ax-404"))

    def test_backup_uses_sync_key_author_when_key_is_trusted(self) -> None:
        body_allowed = "<!-- github-sync:issue=10;type=issue;author=Ax-404 -->\nMission"
        body_denied = "<!-- github-sync:issue=11;type=issue;author=bob-test -->\nAutre"

        self.assertEqual(
            resolve_effective_author(
                forge="gitea",
                forge_author=SYNC_BOT_AUTHOR,
                body=body_allowed,
            ),
            "Ax-404",
        )
        self.assertTrue(
            is_author_allowed(
                forge="gitea",
                forge_author=SYNC_BOT_AUTHOR,
                body=body_allowed,
            )
        )
        self.assertFalse(
            is_author_allowed(
                forge="gitea",
                forge_author=SYNC_BOT_AUTHOR,
                body=body_denied,
            )
        )

    def test_backup_uses_comment_sync_key_author_when_trusted(self) -> None:
        body = "<!-- github-sync:comment=50;kind=comment;issue=10;author=Ax-404 -->\nGo"
        self.assertTrue(
            is_author_allowed(
                forge="gitea",
                forge_author=SYNC_BOT_AUTHOR,
                body=body,
                item_kind="comment",
            )
        )

    def test_backup_falls_back_to_forge_author_when_no_valid_key(self) -> None:
        self.assertTrue(
            is_author_allowed(
                forge="gitea",
                forge_author="Ax-404",
                body="Issue écrite directement sur le secours sans clé.",
            )
        )
        self.assertFalse(
            is_author_allowed(
                forge="gitea",
                forge_author="alice-test",
                body="<!-- github-sync:issue=10;type=issue;author=Ax-404 -->\nFausse clé",
            )
        )
        self.assertFalse(
            is_author_allowed(
                forge="gitea",
                forge_author=SYNC_BOT_AUTHOR,
                body="Ligne avant\n<!-- github-sync:issue=10;type=issue;author=Ax-404 -->",
            )
        )


class TestIssueMapping(unittest.TestCase):
    def test_mapping_reads_github_number_from_key_ignoring_backup_number(self) -> None:
        backup_issue = ForgeIssue(
            number=999,
            title="Mission",
            body="<!-- github-sync:issue=17;type=issue;author=Ax-404 -->\nContenu",
            author=SYNC_BOT_AUTHOR,
        )
        self.assertEqual(map_backup_issue_to_github_number(backup_issue), 17)

    def test_mapping_returns_none_without_valid_key_even_with_backup_number(self) -> None:
        backup_issue = ForgeIssue(
            number=17,
            title="Locale",
            body="Pas de clé ici.",
            author="Ax-404",
        )
        self.assertIsNone(map_backup_issue_to_github_number(backup_issue))

    def test_mapping_comment_uses_only_trusted_key(self) -> None:
        backup_comment = ForgeComment(
            comment_id=300,
            issue_number=999,
            author=SYNC_BOT_AUTHOR,
            body="<!-- github-sync:comment=77;kind=comment;issue=17;author=Ax-404 -->\nOk",
        )
        self.assertEqual(map_backup_comment_to_github_issue_number(backup_comment), 17)
        self.assertIsNone(
            find_github_issue_number(
                body=backup_comment.body,
                forge_author="charlie-test",
                item_kind="comment",
            )
        )


if __name__ == "__main__":
    unittest.main()
