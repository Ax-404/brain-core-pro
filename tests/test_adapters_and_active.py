"""Tests unitaires pour active.py, gitea.py et github.py sans réseau."""

from __future__ import annotations

import io
import unittest
import urllib.error
import urllib.request
from email.message import Message

from brain_core.forge import active as active_module
from brain_core.forge.active import InvalidActiveForgeError, get_active_forge
from brain_core.forge.gitea import (
    BACKUP_PR_LABEL,
    GiteaBackupForge,
    interpret_gitea_issue,
)
from brain_core.forge.github import (
    GitHubApiError,
    GitHubForge,
    MissingGitHubTokenError,
    TransportRequest,
    github_http_transport,
    join,
)
from brain_core.forge.ports import (
    Forge,
    InvalidPullRequestError,
    UnsupportedForgeOperationError,
)
from brain_core.forge.sync_key import SYNC_BOT_AUTHOR


class TestActiveForge(unittest.TestCase):
    def test_defaults_to_github_when_unset(self) -> None:
        self.assertEqual(get_active_forge({}), "github")

    def test_accepts_github_and_gitea(self) -> None:
        self.assertEqual(get_active_forge({"FORGE_ACTIVE": "github"}), "github")
        self.assertEqual(get_active_forge({"FORGE_ACTIVE": "gitea"}), "gitea")

    def test_rejects_unknown_or_empty_value(self) -> None:
        with self.assertRaises(InvalidActiveForgeError):
            get_active_forge({"FORGE_ACTIVE": "gitlab"})
        with self.assertRaises(InvalidActiveForgeError):
            get_active_forge({"FORGE_ACTIVE": ""})

    def test_no_switch_function_exposed(self) -> None:
        public_names = [name for name in dir(active_module) if not name.startswith("_")]
        for forbidden in ("switch", "failover", "fallback", "toggle", "set_active"):
            for name in public_names:
                self.assertNotIn(forbidden, name.lower())

    def test_forge_protocol_exposes_only_safe_operations(self) -> None:
        protocol_attrs = getattr(Forge, "__protocol_attrs__", None)
        self.assertEqual(
            protocol_attrs,
            {
                "list_issues",
                "get_issue",
                "create_issue",
                "add_comment",
                "open_pull_request",
            },
        )


class TestGiteaBackupAdapter(unittest.TestCase):
    def test_reads_pr_as_issue_with_label_and_metadata(self) -> None:
        sha = "1234567890abcdef1234567890abcdef12345678"
        raw_pr_issue = {
            "number": 73,
            "title": "Ajout couche forge",
            "state": "open",
            "user": {"login": SYNC_BOT_AUTHOR},
            "labels": [{"name": BACKUP_PR_LABEL}, {"name": "brain/proposition"}],
            "body": (
                "<!-- github-sync:issue=12;type=pull-request;author=Ax-404 -->\n"
                f"<!-- github-sync:pr;base=main;head=feat/forge;state=open;sha={sha} -->\n"
                "Détails PR."
            ),
        }
        issue = interpret_gitea_issue(raw_pr_issue)
        self.assertTrue(issue.is_pull_request)
        self.assertIsNotNone(issue.pr_metadata)
        assert issue.pr_metadata is not None  # nosec B101 # assertion de test
        self.assertEqual(issue.pr_metadata.base, "main")
        self.assertEqual(issue.pr_metadata.head, "feat/forge")
        self.assertEqual(issue.pr_metadata.state, "open")
        self.assertEqual(issue.pr_metadata.sha, sha)

    def test_issue_with_pr_label_without_metadata_is_not_pr(self) -> None:
        raw_issue = {
            "number": 74,
            "title": "Issue étiquetée sans métadonnées",
            "state": "open",
            "user": {"login": SYNC_BOT_AUTHOR},
            "labels": [{"name": BACKUP_PR_LABEL}],
            "body": "<!-- github-sync:issue=13;type=pull-request;author=Ax-404 -->",
        }
        issue = interpret_gitea_issue(raw_issue)
        self.assertFalse(issue.is_pull_request)
        self.assertIsNone(issue.pr_metadata)

    def test_gitea_backup_forge_refuses_real_pr_on_mirror(self) -> None:
        forge = GiteaBackupForge()
        self.assertIsInstance(forge, Forge)
        with self.assertRaises(UnsupportedForgeOperationError):
            forge.open_pull_request(
                title="PR test",
                body="Corps",
                head="feat/secours",
                base="main",
            )

    def test_gitea_backup_forge_refuses_same_head_and_base(self) -> None:
        forge = GiteaBackupForge()
        with self.assertRaises(InvalidPullRequestError):
            forge.open_pull_request(
                title="PR invalide",
                body="Corps",
                head="main",
                base="main",
            )


class TestGitHubAdapter(unittest.TestCase):
    def test_delegates_to_injected_transport_and_reads_env_token_at_call_time(self) -> None:
        recorded: list[TransportRequest] = []
        env: dict[str, str] = {}

        def fake_transport(req: TransportRequest) -> object:
            recorded.append(req)
            if req.method == "GET" and req.path.endswith("/timeline"):
                return []
            if req.method == "GET" and req.path.endswith("/issues"):
                return [
                    {
                        "number": 5,
                        "title": "Mission initiale",
                        "body": "Texte",
                        "state": "open",
                        "user": {"login": "Ax-404"},
                        "labels": [{"name": "brain/mission-go"}],
                    }
                ]
            if req.method == "POST" and req.path.endswith("/pulls"):
                return {"number": 9, "title": "PR retour", "state": "open"}
            raise AssertionError(f"Requête inattendue : {req}")

        forge = GitHubForge(
            owner="Ax-404",
            repo="brain-core-pro",
            transport=fake_transport,
            environ=env,
        )
        self.assertIsInstance(forge, Forge)

        with self.assertRaises(MissingGitHubTokenError):
            forge.list_issues()

        test_token = "jeton-factice-exemple-invalid"  # nosec B105 # valeur factice
        env["GITHUB_TOKEN"] = test_token

        issues = forge.list_issues(labels=("brain/mission-go",))
        self.assertEqual(len(issues), 1)
        self.assertEqual(issues[0].number, 5)
        self.assertEqual(recorded[0].headers["Authorization"], f"Bearer {test_token}")
        self.assertNotIn(test_token, repr(recorded[0]))
        self.assertNotIn(test_token, repr(forge))

        pr = forge.open_pull_request(
            title="PR retour",
            body="Contenu",
            head="feat/retour",
            base="main",
        )
        self.assertEqual(pr.number, 9)
        self.assertEqual(recorded[1].path, f"/repos/{forge.owner}/{forge.repo}/issues/5/timeline")
        self.assertEqual(recorded[2].path, f"/repos/{forge.owner}/{forge.repo}/pulls")

    def test_refuses_open_pull_request_when_head_equals_base_without_calling_transport(self) -> None:
        called = False

        def forbidden_transport(req: TransportRequest) -> object:
            nonlocal called
            called = True
            return {}

        forge = GitHubForge(
            owner="Ax-404",
            repo="brain-core-pro",
            transport=forbidden_transport,
            token="jeton-argument-factice",  # nosec B106 # valeur factice
        )
        with self.assertRaises(InvalidPullRequestError):
            forge.open_pull_request(
                title="PR interdite",
                body="Ne doit pas passer",
                head="main",
                base="main",
            )
        self.assertFalse(called)

    def test_http_transport_sends_the_prepared_request_through_a_fake_opener(self) -> None:
        captured: list[urllib.request.Request] = []
        token = "jeton-factice-exemple"  # nosec B105 # valeur factice

        class _Response:
            def read(self) -> bytes:
                return b'{"number": 3, "ok": true}'

            def close(self) -> None:
                return None

        def opener(http_request: urllib.request.Request) -> _Response:
            captured.append(http_request)
            return _Response()

        def blocked(*args: object, **kwargs: object) -> object:
            del args, kwargs
            raise AssertionError("connexion")

        original = urllib.request.urlopen
        urllib.request.urlopen = blocked  # type: ignore[assignment]
        try:
            payload = github_http_transport(
                TransportRequest(
                    method="POST",
                    path="/repos/Ax-404/brain-core-pro/issues",
                    headers={
                        "Accept": "application/vnd.github+json",
                        "Authorization": f"Bearer {token}",
                    },
                    json_body={"title": "Titre public"},
                ),
                opener=opener,
            )
        finally:
            urllib.request.urlopen = original

        self.assertEqual(payload, {"number": 3, "ok": True})
        self.assertEqual(len(captured), 1)
        sent = captured[0]
        self.assertEqual(sent.get_method(), "POST")
        self.assertEqual(
            sent.full_url,
            "https://api.github.com/repos/Ax-404/brain-core-pro/issues",
        )
        self.assertNotIn(token, sent.full_url)
        self.assertEqual(sent.get_header("Authorization"), f"Bearer {token}")
        self.assertEqual(sent.data, b'{"title": "Titre public"}')
        prepared = TransportRequest(
            method="POST",
            path="/repos/Ax-404/brain-core-pro/issues",
            headers={"Authorization": f"Bearer {token}"},
        )
        self.assertNotIn(token, repr(prepared))

    def test_http_transport_refuses_a_body_that_is_not_json(self) -> None:
        class _Response:
            def read(self) -> bytes:
                return b"pas-du-json"

            def close(self) -> None:
                return None

        with self.assertRaises(GitHubApiError):
            github_http_transport(
                TransportRequest(
                    method="GET",
                    path="/repos/Ax-404/brain-core-pro/issues",
                    headers={"Accept": "application/vnd.github+json"},
                    params={"state": "open"},
                ),
                opener=lambda _request: _Response(),
            )

    def test_join_keeps_the_path_built_by_the_forge(self) -> None:
        path = "/repos/Ax-404/brain-core-pro/issues"
        self.assertEqual(
            join("https://api.github.com", path),
            "https://api.github.com/repos/Ax-404/brain-core-pro/issues",
        )

    def test_urlopen_is_the_real_send_and_stays_fake_in_tests(self) -> None:
        captured: list[urllib.request.Request] = []

        class _Response:
            def read(self) -> bytes:
                return b'{"number": 1}'

            def close(self) -> None:
                return None

        def fake_urlopen(http_request: urllib.request.Request) -> _Response:
            captured.append(http_request)
            return _Response()

        original = urllib.request.urlopen
        urllib.request.urlopen = fake_urlopen  # type: ignore[assignment]
        try:
            payload = github_http_transport(
                TransportRequest(
                    method="GET",
                    path="/repos/Ax-404/brain-core-pro/issues",
                    headers={"Accept": "application/vnd.github+json"},
                    params={"state": "open"},
                )
            )
        finally:
            urllib.request.urlopen = original
        self.assertEqual(payload, {"number": 1})
        self.assertEqual(
            captured[0].full_url,
            f"{join('https://api.github.com', '/repos/Ax-404/brain-core-pro/issues')}?state=open",
        )
        self.assertIsInstance(captured[0], urllib.request.Request)

    def test_http_error_still_returns_status_and_body(self) -> None:
        def opener(http_request: urllib.request.Request) -> object:
            del http_request
            raise urllib.error.HTTPError(
                "https://api.github.com/repos/Ax-404/brain-core-pro/issues",
                422,
                "refus",
                Message(),
                io.BytesIO(b'{"message":"refus"}'),
            )

        result = github_http_transport(
            TransportRequest(
                method="POST",
                path="/repos/Ax-404/brain-core-pro/issues",
                headers={"Accept": "application/vnd.github+json"},
                json_body={"title": "Titre public"},
            ),
            opener=opener,
        )
        self.assertEqual(result["status"], 422)
        self.assertEqual(result["body"], '{"message":"refus"}')

    def test_other_error_hides_the_token(self) -> None:
        token = "jeton-factice-exemple"  # nosec B105 # valeur factice

        def opener(http_request: urllib.request.Request) -> object:
            del http_request
            raise OSError(f"panne {token} puis {token}")

        with self.assertRaises(GitHubApiError) as caught:
            github_http_transport(
                TransportRequest(
                    method="GET",
                    path="/repos/Ax-404/brain-core-pro/issues",
                    headers={"Authorization": f"Bearer {token}"},
                ),
                opener=opener,
            )
        message = str(caught.exception)
        self.assertNotIn(token, message)
        self.assertEqual(message.count("***"), 2)


if __name__ == "__main__":
    unittest.main()
