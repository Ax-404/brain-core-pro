"""Tests unitaires pour l'analyse stricte des clés de synchronisation."""

from __future__ import annotations

import unittest

from brain_core.forge.sync_key import (
    SYNC_BOT_AUTHOR,
    parse_comment_sync_key,
    parse_issue_sync_key,
    parse_pr_metadata,
)


class TestIssueSyncKey(unittest.TestCase):
    def test_valid_issue_key_on_first_line(self) -> None:
        body = (
            "<!-- github-sync:issue=42;type=issue;author=Ax-404 -->\n"
            "\n"
            "Texte de la mission publique."
        )
        key = parse_issue_sync_key(body, forge_author=SYNC_BOT_AUTHOR)
        self.assertIsNotNone(key)
        assert key is not None  # nosec B101 # assertion de test
        self.assertEqual(key.issue_number, 42)
        self.assertEqual(key.item_type, "issue")
        self.assertEqual(key.author, "Ax-404")

    def test_valid_pull_request_issue_key(self) -> None:
        body = "<!-- github-sync:issue=108;type=pull-request;author=alice-test -->\r\nCorps"
        key = parse_issue_sync_key(body, forge_author=SYNC_BOT_AUTHOR)
        self.assertIsNotNone(key)
        assert key is not None  # nosec B101 # assertion de test
        self.assertEqual(key.issue_number, 108)
        self.assertEqual(key.item_type, "pull-request")
        self.assertEqual(key.author, "alice-test")

    def test_rejects_key_not_on_first_line(self) -> None:
        body = (
            "Ligne d'introduction\n"
            "<!-- github-sync:issue=42;type=issue;author=Ax-404 -->\n"
        )
        self.assertIsNone(parse_issue_sync_key(body, forge_author=SYNC_BOT_AUTHOR))

    def test_rejects_key_after_leading_blank_line(self) -> None:
        body = "\n<!-- github-sync:issue=42;type=issue;author=Ax-404 -->"
        self.assertIsNone(parse_issue_sync_key(body, forge_author=SYNC_BOT_AUTHOR))

    def test_rejects_wrong_forge_author(self) -> None:
        body = "<!-- github-sync:issue=42;type=issue;author=Ax-404 -->"
        self.assertIsNone(parse_issue_sync_key(body, forge_author="alice-test"))
        self.assertIsNone(parse_issue_sync_key(body, forge_author="Ax-404"))

    def test_rejects_unknown_issue_type(self) -> None:
        body = "<!-- github-sync:issue=42;type=discussion;author=Ax-404 -->"
        self.assertIsNone(parse_issue_sync_key(body, forge_author=SYNC_BOT_AUTHOR))

    def test_rejects_non_positive_issue_number(self) -> None:
        body = "<!-- github-sync:issue=0;type=issue;author=Ax-404 -->"
        self.assertIsNone(parse_issue_sync_key(body, forge_author=SYNC_BOT_AUTHOR))


class TestCommentSyncKey(unittest.TestCase):
    def test_valid_comment_key(self) -> None:
        body = (
            "<!-- github-sync:comment=901;kind=comment;issue=42;author=Ax-404 -->\n"
            "Réponse sur l'issue."
        )
        key = parse_comment_sync_key(body, forge_author=SYNC_BOT_AUTHOR)
        self.assertIsNotNone(key)
        assert key is not None  # nosec B101 # assertion de test
        self.assertEqual(key.comment_id, 901)
        self.assertEqual(key.kind, "comment")
        self.assertEqual(key.issue_number, 42)
        self.assertEqual(key.author, "Ax-404")

    def test_valid_review_comment_key(self) -> None:
        body = "<!-- github-sync:comment=902;kind=review-comment;issue=12;author=bob-test -->"
        key = parse_comment_sync_key(body, forge_author=SYNC_BOT_AUTHOR)
        self.assertIsNotNone(key)
        assert key is not None  # nosec B101 # assertion de test
        self.assertEqual(key.comment_id, 902)
        self.assertEqual(key.kind, "review-comment")
        self.assertEqual(key.issue_number, 12)
        self.assertEqual(key.author, "bob-test")

    def test_rejects_comment_key_not_on_first_line(self) -> None:
        body = (
            "Bonjour\n"
            "<!-- github-sync:comment=901;kind=comment;issue=42;author=Ax-404 -->"
        )
        self.assertIsNone(parse_comment_sync_key(body, forge_author=SYNC_BOT_AUTHOR))

    def test_rejects_comment_key_wrong_forge_author(self) -> None:
        body = "<!-- github-sync:comment=901;kind=comment;issue=42;author=Ax-404 -->"
        self.assertIsNone(parse_comment_sync_key(body, forge_author="bob-test"))

    def test_rejects_comment_key_unknown_kind(self) -> None:
        body = "<!-- github-sync:comment=901;kind=commit-comment;issue=42;author=Ax-404 -->"
        self.assertIsNone(parse_comment_sync_key(body, forge_author=SYNC_BOT_AUTHOR))


class TestPullRequestMetadata(unittest.TestCase):
    def test_valid_pr_metadata_on_separate_line(self) -> None:
        sha = "0123456789abcdef0123456789abcdef01234567"
        body = (
            "<!-- github-sync:issue=55;type=pull-request;author=Ax-404 -->\n"
            f"<!-- github-sync:pr;base=main;head=feat/forge;state=open;sha={sha} -->\n"
            "Description de la pull request."
        )
        meta = parse_pr_metadata(body, forge_author=SYNC_BOT_AUTHOR)
        self.assertIsNotNone(meta)
        assert meta is not None  # nosec B101 # assertion de test
        self.assertEqual(meta.base, "main")
        self.assertEqual(meta.head, "feat/forge")
        self.assertEqual(meta.state, "open")
        self.assertEqual(meta.sha, sha)

    def test_rejects_invalid_pr_metadata_sha_or_state_or_author(self) -> None:
        short_sha = "0123456789abcdef"
        body_short = f"<!-- github-sync:pr;base=main;head=feat/a;state=open;sha={short_sha} -->"
        self.assertIsNone(parse_pr_metadata(body_short, forge_author=SYNC_BOT_AUTHOR))

        valid_sha = "a" * 40
        body_bad_state = f"<!-- github-sync:pr;base=main;head=feat/a;state=draft;sha={valid_sha} -->"
        self.assertIsNone(parse_pr_metadata(body_bad_state, forge_author=SYNC_BOT_AUTHOR))

        body_ok = f"<!-- github-sync:pr;base=main;head=feat/a;state=merged;sha={valid_sha} -->"
        self.assertIsNone(parse_pr_metadata(body_ok, forge_author="alice-test"))


if __name__ == "__main__":
    unittest.main()
