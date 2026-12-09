"""Statut de vérification, hors réseau. Le dépôt d'exemple reste example.invalid."""

from __future__ import annotations

import json
import unittest
from datetime import datetime, timezone

from brain_core.commande import run
from brain_core.contracts import DEFAULT_AUTHORIZED_AUTHOR, MISSION_GO_LABEL, STOP_LABEL
from brain_core.forge.github import GitHubForge
from brain_core.forge.ports import ForgeError, ForgeIssue
from brain_core.statut import (
    CONTEXT,
    AgentPull,
    ForeignCheck,
    closure_of,
    publish,
    publish_main,
)


REPO = "example.invalid/projet"
SHA_A = "a" * 40
SHA_B = "b" * 40
TITLE = "TITRE-NE-DOIT-PAS-FUIR"
URL = "https://example.invalid/secret-chemin"
TOKEN = "jeton-factice"  # nosec B105 # valeur factice
WHEN = datetime(2026, 1, 1, tzinfo=timezone.utc)


class _Clock:
    def __call__(self) -> datetime:
        return WHEN


class _Port:
    def __init__(self) -> None:
        self.pulls: tuple[AgentPull, ...] = ()
        self.checks: dict[str, tuple[ForeignCheck, ...]] = {}
        self.statuses: dict[str, str | None] = {}
        self.answers: list[str] = []
        self.puts: list[tuple[str, str]] = []

    def agent_pulls(self) -> tuple[AgentPull, ...]:
        return self.pulls

    def foreign_checks(self, sha: str) -> tuple[ForeignCheck, ...]:
        return self.checks.get(sha, ())

    def current_status(self, sha: str) -> str | None:
        return self.statuses.get(sha)

    def put_status(self, sha: str, state: str) -> str:
        self.puts.append((sha, state))
        answer = self.answers.pop(0) if self.answers else "ok"
        if answer == "ok":
            self.statuses[sha] = state
        return answer


class _Cursor:
    def __init__(self, store: _Store) -> None:
        self._store = store
        self._rows: list[tuple[object, ...]] = []

    def execute(self, query: str, params: object = None) -> None:
        del query, params
        self._rows = []

    def fetchone(self) -> None:
        return None

    def fetchall(self) -> list[tuple[object, ...]]:
        return []

    def close(self) -> None:
        return None


class _Store:
    def cursor(self) -> _Cursor:
        return _Cursor(self)

    def commit(self) -> None:
        return None

    def rollback(self) -> None:
        return None

    def close(self) -> None:
        return None


class _Main(_Port):
    def __init__(self) -> None:
        super().__init__()
        self.heads: list[str] = []
        self.checked: list[str] = []

    def main_head(self) -> str:
        if not self.heads:
            raise ForgeError(TOKEN)
        if len(self.heads) == 1:
            return self.heads[0]
        return self.heads.pop(0)

    def foreign_checks(self, sha: str) -> tuple[ForeignCheck, ...]:
        self.checked.append(sha)
        return super().foreign_checks(sha)


class _Forge(_Port):
    def __init__(self, rounds: list[list[ForgeIssue]]) -> None:
        super().__init__()
        self._rounds = rounds
        self._index = 0
        self._current: list[ForgeIssue] = []

    def list_issues(self, *, state: str = "open", labels: object = None) -> list[ForgeIssue]:
        del labels
        self._current = self._rounds[self._index]
        self._index += 1
        return [issue for issue in self._current if issue.state == state]

    def get_issue(self, number: int) -> ForgeIssue:
        for issue in self._current:
            if issue.number == number:
                return issue
        raise ForgeError("absente")


class _MainForge(_Forge):
    def __init__(self, rounds: list[list[ForgeIssue]], sha: str) -> None:
        super().__init__(rounds)
        self._sha = sha

    def main_head(self) -> str:
        return self._sha


def _issue(number: int, labels: tuple[str, ...]) -> ForgeIssue:
    return ForgeIssue(
        number=number,
        title=TITLE,
        body=(
            "### OBJECTIF\nvoir "
            + URL
            + " "
            + TOKEN
            + "\n### FINI QUAND\ntermine\n### JAMAIS\nrien\n"
            "### CRITÈRES D'ACCEPTATION\nun critère\n"
            "### FICHIERS CONCERNÉS\npaquet/exemple.py\n"
            "### HORS PÉRIMÈTRE\nhors de ce lot\n"
            "### TESTS ATTENDUS\npytest du lot"
        ),
        author=DEFAULT_AUTHORIZED_AUTHOR,
        state="open",
        labels=labels,
    )


def _pull(number: int, sha: str, *, head: str, merged: bool = False) -> AgentPull:
    return AgentPull(number=number, sha=sha, head=head, merged=merged)


def _pr_checks(
    test: str = "success",
    revue: str = "success",
) -> tuple[ForeignCheck, ...]:
    return (
        ForeignCheck("test", test),
        ForeignCheck("revue-croisee", revue),
    )


def _lines(captured: object) -> list[dict[str, object]]:
    output = getattr(captured, "output")
    return [json.loads(line[line.index("{") :]) for line in output]


class TestStatusDecisions(unittest.TestCase):
    def test_success_is_idempotent_until_a_new_push(self) -> None:
        port = _Port()
        port.pulls = (_pull(7, SHA_A, head="mission/2"),)
        port.checks = {
            SHA_A: _pr_checks(),
            SHA_B: _pr_checks(),
        }
        first = publish(port)
        self.assertEqual([(item.decision, item.reason) for item in first], [("pose", "success")])
        self.assertEqual(port.puts, [(SHA_A, "success")])
        second = publish(port)
        self.assertEqual([(item.decision, item.reason) for item in second], [("pose", "idempotent")])
        self.assertEqual(len(port.puts), 1)
        port.pulls = (_pull(7, SHA_B, head="mission/2"),)
        third = publish(port)
        self.assertEqual(third[0].sha, SHA_B)
        self.assertEqual(third[0].reason, "success")
        self.assertEqual(port.puts[-1], (SHA_B, "success"))
        self.assertEqual(closure_of(port), {2: "verified"})

    def test_failure_permission_retry_and_pending_do_not_leak(self) -> None:
        port = _Port()
        port.pulls = (_pull(4, SHA_A, head="cursor/demande"),)
        port.checks = {SHA_A: (ForeignCheck("test", "failure"),)}
        failed = publish(port)
        self.assertEqual((failed[0].decision, failed[0].reason, failed[0].issue), ("echec", "failure", None))
        self.assertEqual(port.puts, [(SHA_A, "failure")])
        port.puts.clear()
        port.statuses.clear()
        port.answers = ["permission"]
        port.checks = {SHA_A: _pr_checks()}
        refused = publish(port)
        self.assertEqual((refused[0].decision, refused[0].reason), ("refus", "permission"))
        self.assertEqual(len(port.puts), 1)
        port.puts.clear()
        port.answers = ["unavailable", "unavailable", "ok"]
        retried = publish(port)
        self.assertEqual(retried[0].reason, "success")
        self.assertEqual(len(port.puts), 3)
        port.puts.clear()
        port.statuses.clear()
        port.answers = ["unavailable", "unavailable", "unavailable"]
        exhausted = publish(port)
        self.assertEqual((exhausted[0].decision, exhausted[0].reason), ("echec", "retry"))
        self.assertEqual(len(port.puts), 3)
        self.assertNotIn(SHA_A, port.statuses)
        port.checks = {SHA_A: _pr_checks(test="pending", revue="success")}
        waiting = publish(port)
        self.assertEqual((waiting[0].decision, waiting[0].reason), ("attente", "pending"))
        text = repr(waiting)
        self.assertNotIn(TITLE, text)
        self.assertNotIn(URL, text)
        self.assertNotIn(TOKEN, text)

    def test_a_merged_unverified_head_is_not_posted_and_closes_the_loop(self) -> None:
        port = _Port()
        port.pulls = (_pull(9, SHA_A, head="mission/2", merged=True), _pull(3, SHA_B, head="main"))
        port.checks = {SHA_A: _pr_checks(test="pending", revue="success")}
        decisions = publish(port)
        self.assertEqual([(item.pull, item.decision) for item in decisions], [(9, "attente")])
        self.assertEqual(port.puts, [])
        self.assertEqual(closure_of(port), {2: "merged"})


class _Transport:
    def __init__(self, answers: list[object]) -> None:
        self.answers = answers
        self.calls: list[tuple[str, str, object]] = []

    def __call__(self, request: object) -> object:
        method = getattr(request, "method")
        path = getattr(request, "path")
        body = getattr(request, "json_body")
        self.calls.append((str(method), str(path), body))
        if not self.answers:
            return {"status": 500, "body": TOKEN}
        return self.answers.pop(0)


class TestMainHead(unittest.TestCase):
    def test_posts_success_on_main_and_stays_idempotent(self) -> None:
        port = _Main()
        port.heads = [SHA_A]
        port.checks = {SHA_A: (ForeignCheck("test", "success"),)}
        with self.assertNoLogs("brain_core.statut", level="WARNING"):
            first = publish_main(port)
            second = publish_main(port)
        self.assertEqual(
            [(item.decision, item.reason, item.sha, item.pull) for item in first],
            [("pose", "success", SHA_A, 0)],
        )
        self.assertEqual(second[0].reason, "idempotent")
        self.assertEqual(port.puts, [(SHA_A, "success")])
        self.assertEqual(port.checked, [SHA_A, SHA_A])

    def test_a_moving_main_keeps_the_checked_sha(self) -> None:
        port = _Main()
        port.heads = [SHA_A, SHA_B]
        port.checks = {SHA_A: (ForeignCheck("test", "success"),), SHA_B: (ForeignCheck("test", "failure"),)}
        with self.assertLogs("brain_core.statut", level="WARNING") as captured:
            decision = publish_main(port)
        self.assertEqual(decision[0].sha, SHA_A)
        self.assertEqual(decision[0].reason, "success")
        self.assertEqual(port.puts, [(SHA_A, "success")])
        self.assertEqual(port.checked, [SHA_A])
        self.assertIn("advanced", captured.output[0])
        self.assertNotIn(SHA_B, " ".join(captured.output))
        self.assertNotIn(TOKEN, " ".join(captured.output))

    def test_failed_checks_post_failure(self) -> None:
        port = _Main()
        port.heads = [SHA_A]
        port.checks = {SHA_A: (ForeignCheck("test", "failure"),)}
        decision = publish_main(port)
        self.assertEqual((decision[0].decision, decision[0].reason), ("echec", "failure"))
        self.assertEqual(port.puts, [(SHA_A, "failure")])

    def test_permission_and_server_errors_do_not_crash(self) -> None:
        refused = _Main()
        refused.heads = [SHA_A]
        refused.checks = {SHA_A: (ForeignCheck("test", "success"),)}
        refused.answers = ["permission"]
        with self.assertLogs("brain_core.statut", level="WARNING") as captured:
            decision = publish_main(refused)
        self.assertEqual((decision[0].decision, decision[0].reason), ("refus", "permission"))
        self.assertEqual(refused.puts, [(SHA_A, "success")])
        self.assertIn("permission", captured.output[0])
        self.assertNotIn(TOKEN, " ".join(captured.output))
        server = _Main()
        server.heads = [SHA_A]
        server.checks = {SHA_A: (ForeignCheck("test", "success"),)}
        server.answers = ["unavailable", "unavailable", "unavailable"]
        with self.assertLogs("brain_core.statut", level="WARNING") as captured:
            exhausted = publish_main(server)
        self.assertEqual((exhausted[0].decision, exhausted[0].reason), ("echec", "retry"))
        self.assertEqual(len(server.puts), 3)
        self.assertIn("retry", captured.output[0])
        self.assertNotIn(TOKEN, " ".join(captured.output))

    def test_unreadable_head_is_logged_without_the_error_text(self) -> None:
        port = _Main()
        with self.assertLogs("brain_core.statut", level="WARNING") as captured:
            decision = publish_main(port)
        self.assertEqual(decision[0].reason, "unavailable")
        self.assertEqual(port.puts, [])
        self.assertNotIn(TOKEN, " ".join(captured.output))

    def test_pull_posting_does_not_follow_main(self) -> None:
        port = _Main()
        port.heads = [SHA_B]
        port.pulls = (_pull(7, SHA_A, head="mission/2"),)
        port.checks = {SHA_A: _pr_checks()}
        decisions = publish(port)
        self.assertEqual([(item.sha, item.reason) for item in decisions], [(SHA_A, "success")])
        self.assertEqual(port.puts, [(SHA_A, "success")])

    def test_github_client_posts_the_checked_main_sha(self) -> None:
        transport = _Transport(
            [
                {"sha": SHA_A, "html_url": URL},
                {"check_runs": [{"name": "test", "status": "completed", "conclusion": "success"}]},
                {"sha": SHA_B},
                [],
                {"state": "success", "context": CONTEXT, "description": "controles_passes"},
            ]
        )
        forge = GitHubForge(owner="example.invalid", repo="projet", transport=transport, token=TOKEN)
        with self.assertLogs("brain_core.statut", level="WARNING") as captured:
            decision = publish_main(forge)
        self.assertEqual((decision[0].sha, decision[0].reason), (SHA_A, "success"))
        posts = [call for call in transport.calls if call[0] == "POST"]
        self.assertEqual(len(posts), 1)
        self.assertEqual(posts[0][1], f"/repos/example.invalid/projet/statuses/{SHA_A}")
        self.assertEqual(posts[0][2], {"state": "success", "context": CONTEXT, "description": "controles_passes"})
        self.assertNotIn(SHA_B, posts[0][1])
        self.assertNotIn(URL, " ".join(captured.output))
        self.assertNotIn(TOKEN, " ".join(captured.output))


class TestGitHubClient(unittest.TestCase):
    def test_posts_the_exact_context_and_retries_permission(self) -> None:
        sha = SHA_A
        transport = _Transport(
            [
                [
                    {
                        "number": 8,
                        "merged_at": None,
                        "title": TITLE,
                        "html_url": URL,
                        "head": {"ref": "mission/2", "sha": sha},
                    },
                    {
                        "number": 1,
                        "merged": False,
                        "head": {"ref": "main", "sha": SHA_B},
                    },
                ],
                {
                    "check_runs": [
                        {"name": "test", "status": "completed", "conclusion": "success"},
                        {
                            "name": "revue-croisee",
                            "status": "completed",
                            "conclusion": "success",
                        },
                    ]
                },
                [],
                {"status": 500, "body": TOKEN},
                {"status": 500, "body": TOKEN},
                {"state": "success", "context": CONTEXT, "description": "controles_passes"},
            ]
        )
        forge = GitHubForge(owner="example.invalid", repo="projet", transport=transport, token=TOKEN)
        decisions = publish(forge)
        self.assertEqual((decisions[0].decision, decisions[0].reason, decisions[0].issue), ("pose", "success", 2))
        posts = [call for call in transport.calls if call[0] == "POST"]
        self.assertEqual(len(posts), 3)
        self.assertEqual(posts[-1][1], f"/repos/example.invalid/projet/statuses/{sha}")
        self.assertEqual(
            posts[-1][2],
            {"state": "success", "context": CONTEXT, "description": "controles_passes"},
        )
        self.assertNotIn(TITLE, repr(posts))
        self.assertNotIn(URL, repr(posts))
        transport.answers = [
            [{"number": 8, "merged": False, "head": {"ref": "mission/2", "sha": sha}}],
            {
                "check_runs": [
                    {"name": "test", "status": "completed", "conclusion": "failure"},
                    {"name": "revue-croisee", "status": "completed", "conclusion": "success"},
                ]
            },
            [],
            {"status": 403, "body": TOKEN},
        ]
        refused = publish(forge)
        self.assertEqual((refused[0].decision, refused[0].reason), ("refus", "permission"))
        self.assertEqual(sum(1 for call in transport.calls if call[0] == "POST"), 4)

    def test_a_new_push_is_posted_again(self) -> None:
        transport = _Transport(
            [
                [{"number": 8, "merged_at": None, "head": {"ref": "cursor/demande", "sha": SHA_A}}],
                {
                    "check_runs": [
                        {"name": "test", "status": "completed", "conclusion": "success"},
                        {
                            "name": "revue-croisee",
                            "status": "completed",
                            "conclusion": "success",
                        },
                    ]
                },
                [],
                {"state": "success", "context": CONTEXT},
                [{"number": 8, "merged_at": None, "head": {"ref": "cursor/demande", "sha": SHA_B}}],
                {
                    "check_runs": [
                        {"name": "test", "status": "completed", "conclusion": "success"},
                        {
                            "name": "revue-croisee",
                            "status": "completed",
                            "conclusion": "success",
                        },
                    ]
                },
                [],
                {"state": "success", "context": CONTEXT},
            ]
        )
        forge = GitHubForge(owner="example.invalid", repo="projet", transport=transport, token=TOKEN)
        self.assertEqual(publish(forge)[0].sha, SHA_A)
        self.assertEqual(publish(forge)[0].sha, SHA_B)
        posted = [call[1] for call in transport.calls if call[0] == "POST"]
        self.assertEqual(posted, [
            f"/repos/example.invalid/projet/statuses/{SHA_A}",
            f"/repos/example.invalid/projet/statuses/{SHA_B}",
        ])


class TestLoopClosure(unittest.TestCase):
    def test_an_open_issue_still_launches_until_the_pull_is_closed(self) -> None:
        opened = self._run(_Forge([[_issue(2, (MISSION_GO_LABEL,))], [_issue(1, (STOP_LABEL,))]]))
        self.assertIs(opened.ticks[0].phase.value, "authorization")
        merged = _Forge([[_issue(2, (MISSION_GO_LABEL,))], [_issue(1, (STOP_LABEL,))]])
        merged.pulls = (_pull(9, SHA_A, head="mission/2", merged=True),)
        merged.checks = {SHA_A: _pr_checks(test="pending", revue="success")}
        with self.assertLogs("brain_core.cycle_journal", level="INFO") as captured:
            result = self._run(merged)
        self.assertIsNone(result.ticks[0].phase)
        self.assertIsNone(result.ticks[0].active)
        text = "\n".join(captured.output)
        self.assertNotIn(TITLE, text)
        self.assertNotIn(URL, text)
        self.assertNotIn(TOKEN, text)
        rows = _lines(captured)
        issue = next(row for row in rows if row.get("kind") == "issue" and row.get("issue") == 2)
        status = next(row for row in rows if row.get("kind") == "status")
        self.assertEqual((issue["decision"], issue["reason"]), ("refuse", "merged"))
        self.assertEqual((status["decision"], status["reason"], status["context"]), ("attente", "pending", CONTEXT))
        self.assertEqual(merged.puts, [])

    def test_a_verified_pull_is_not_relaunched(self) -> None:
        forge = _Forge([[_issue(2, (MISSION_GO_LABEL,))], [_issue(1, (STOP_LABEL,))]])
        forge.pulls = (_pull(9, SHA_A, head="mission/2"),)
        forge.checks = {SHA_A: _pr_checks()}
        forge.statuses = {SHA_A: "success"}
        result = self._run(forge)
        self.assertIsNone(result.ticks[0].phase)
        self.assertEqual(forge.puts, [])
        self.assertEqual(closure_of(forge), {2: "verified"})

    def test_the_cycle_records_the_checked_main_sha(self) -> None:
        forge = _MainForge(
            [[_issue(2, (MISSION_GO_LABEL,))], [_issue(1, (STOP_LABEL,))]],
            SHA_A,
        )
        forge.checks = {SHA_A: (ForeignCheck("test", "success"),)}
        with self.assertLogs("brain_core.cycle_journal", level="INFO") as captured:
            self._run(forge)
        status = next(row for row in _lines(captured) if row.get("kind") == "status" and row.get("sha") == SHA_A)
        self.assertEqual((status["decision"], status["reason"], status["context"]), ("pose", "success", CONTEXT))
        self.assertNotIn("pull", status)
        self.assertEqual(forge.puts, [(SHA_A, "success")])
        text = "\n".join(captured.output)
        self.assertNotIn(TOKEN, text)
        self.assertNotIn(URL, text)

    def _run(self, forge: _Forge) -> object:
        return run(
            forge,
            repository=REPO,
            sleep=lambda _duration: None,
            clock=_Clock(),
            connection=_Store(),
        )
