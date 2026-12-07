"""Contrôle avant déploiement, hors réseau. La recette reste exigée."""

from __future__ import annotations

import ast
import inspect
import os
import unittest
from collections.abc import Mapping
from pathlib import Path
from unittest.mock import patch

from brain_core.controle import (
    ControleErreur,
    console,
    evaluate,
    main,
)
from brain_core.forge.github import RECETTE_CONTEXT, TransportRequest
from brain_core.forge.ports import ForgeError
from brain_core.persistence import MIGRATIONS_DIR, MigrationError, assert_migration_names
from brain_core.statut import CONTEXT


ROOT = Path(__file__).resolve().parents[1]
SHA = "a" * 40
OTHER = "b" * 40
SECRET = "jeton-factice"  # nosec B105 # valeur factice
HIDDEN = "https://example.invalid/secret"
_NAMES = tuple(sorted(path.name for path in MIGRATIONS_DIR.glob("*.sql")))
_READS = ("main_head", "job", "verification", "recette", "migrations")


class _Reads:
    def __init__(self) -> None:
        self.head = SHA
        self.job_state = "success"
        self.verification_state = "success"
        self.recette_state = "success"
        self.names = _NAMES
        self.error = ""
        self.calls: list[str] = []
        self.writes = 0

    def main_head(self) -> str:
        self._touch("main_head")
        return self.head

    def job(self, sha: str) -> str:
        self._touch("job")
        return self.job_state

    def verification(self, sha: str) -> str:
        self._touch("verification")
        return self.verification_state

    def recette(self, sha: str) -> str:
        self._touch("recette")
        return self.recette_state

    def migrations(self, sha: str) -> tuple[str, ...]:
        self._touch("migrations")
        return self.names

    def put_status(self, sha: str, state: str) -> str:
        self.writes += 1
        return state

    def put_recette(self, sha: str, state: str) -> str:
        self.writes += 1
        return state

    def _touch(self, name: str) -> None:
        self.calls.append(name)
        if self.error == name:
            raise ForgeError(SECRET)
        if self.error == f"{name}-refus":
            raise ControleErreur("refus")


class _Queue:
    def __init__(self, replies: list[object]) -> None:
        self._replies = list(replies)
        self.calls: list[tuple[str, str]] = []

    def __call__(self, request: TransportRequest) -> object:
        self.calls.append((request.method, request.path))
        if request.method != "GET":
            raise AssertionError(request.method)
        if SECRET in request.path:
            raise AssertionError("chemin")
        if not self._replies:
            raise AssertionError("vide")
        return self._replies.pop(0)


def _silence(text: str) -> None:
    if SECRET in text or "example.invalid" in text or "GITHUB_TOKEN" in text:
        raise AssertionError("fuite")


class TestControle(unittest.TestCase):
    def test_a_green_sha_is_read_only(self) -> None:
        lecture = _Reads()
        code, text = self._capture([SHA], lecture=lecture)
        self.assertEqual(code, 0)
        self.assertIn("reason=ok", text)
        self.assertEqual(lecture.calls, list(_READS))
        self.assertEqual(lecture.writes, 0)
        _silence(text)

    def test_a_sha_that_is_not_the_head_fails(self) -> None:
        lecture = _Reads()
        lecture.head = OTHER
        code, text = self._capture([SHA], lecture=lecture)
        self.assertEqual(code, 1)
        self.assertIn("reason=tete", text)
        self.assertNotIn("reason=ok", text)
        self.assertIn("recette", lecture.calls)
        self.assertEqual(lecture.writes, 0)

    def test_each_gap_names_its_reason(self) -> None:
        cases = (
            ("job_state", "absent", "job_absent"),
            ("job_state", "failure", "job_echec"),
            ("job_state", "pending", "job_attente"),
            ("verification_state", "absent", "verification_absent"),
            ("verification_state", "failure", "verification_echec"),
            ("verification_state", "pending", "verification_attente"),
            ("verification_state", "error", "verification_echec"),
            ("recette_state", "absent", "recette_absent"),
            ("recette_state", "failure", "recette_echec"),
            ("recette_state", "pending", "recette_attente"),
            ("recette_state", "error", "recette_echec"),
        )
        for attr, state, reason in cases:
            with self.subTest(reason=reason):
                lecture = _Reads()
                setattr(lecture, attr, state)
                code, text = self._capture([SHA], lecture=lecture)
                self.assertEqual(code, 1)
                self.assertIn(f"reason={reason}", text)
                self.assertNotIn("reason=ok", text)
                self.assertIn("recette", lecture.calls)
                self.assertEqual(lecture.writes, 0)

    def test_a_missing_migration_fails(self) -> None:
        lecture = _Reads()
        dropped = next(name for name in _NAMES if name.endswith(".down.sql"))
        lecture.names = tuple(name for name in _NAMES if name != dropped)
        code, text = self._capture([SHA], lecture=lecture)
        self.assertEqual(code, 1)
        self.assertIn("reason=migrations", text)
        self.assertNotIn(dropped, text)
        self.assertEqual(lecture.writes, 0)
        lecture.names = ()
        empty, empty_text = self._capture([SHA], lecture=lecture)
        self.assertEqual(empty, 1)
        self.assertIn("reason=migrations", empty_text)

    def test_several_gaps_are_all_named(self) -> None:
        lecture = _Reads()
        lecture.head = OTHER
        lecture.recette_state = "pending"
        lecture.names = ()
        code, text = self._capture([SHA], lecture=lecture)
        self.assertEqual(code, 1)
        self.assertIn("reason=tete", text)
        self.assertIn("reason=recette_attente", text)
        self.assertIn("reason=migrations", text)
        self.assertNotIn("reason=ok", text)

    def test_a_forge_refusal_and_a_broken_read_hide_the_token(self) -> None:
        refused = _Reads()
        refused.error = "job-refus"
        code, text = self._capture([SHA], lecture=refused)
        self.assertEqual(code, 1)
        self.assertIn("reason=refus", text)
        self.assertEqual(refused.writes, 0)
        _silence(text)
        broken = _Reads()
        broken.error = "main_head"
        broken_code, broken_text = self._capture([SHA], lecture=broken)
        self.assertEqual(broken_code, 1)
        self.assertIn("reason=illisible", broken_text)
        self.assertNotIn("reason=ok", broken_text)
        _silence(broken_text)

    def test_a_hostile_state_is_not_copied(self) -> None:
        lecture = _Reads()
        lecture.recette_state = SECRET
        code, text = self._capture([SHA], lecture=lecture)
        self.assertEqual(code, 1)
        self.assertIn("reason=illisible", text)
        _silence(text)

    def test_nothing_waives_the_recette(self) -> None:
        source = (ROOT / "src" / "brain_core" / "controle.py").read_text(encoding="utf-8")
        for needle in ("sans-recette", "sans_recette", "SANS_RECETTE", "skip_recette", "dispense"):
            self.assertNotIn(needle, source)
        tree = ast.parse(source)
        self.assertEqual(_env_keys(tree), ["_OWNER", "_REPO"])
        points = _function(tree, "_points")
        self.assertEqual(_invoke_literals(points), ["job", "verification", "recette"])
        recette = _invoke_named(points, "recette")
        self.assertFalse(_under_if(_parents(points), recette))
        self.assertEqual(tuple(inspect.signature(evaluate).parameters), ("sha", "lecture"))
        with self.assertRaises(TypeError):
            inspect.signature(evaluate).bind(SHA, _Reads(), skip=True)
        with self.assertRaises(TypeError):
            inspect.signature(main).bind([SHA], sans_recette=True)
        waived = {"SANS_RECETTE": "1", "BRAIN_SANS_RECETTE": "1", "CONTROLE_SANS_RECETTE": "1"}
        blocked = _Reads()
        blocked.recette_state = "absent"
        code, text = self._capture([SHA, "--sans-recette"], lecture=blocked, environ=waived)
        self.assertEqual(code, 1)
        self.assertIn("reason=usage", text)
        self.assertEqual(blocked.calls, [])
        again, again_text = self._capture([SHA], lecture=blocked, environ=waived)
        self.assertEqual(again, 1)
        self.assertIn("reason=recette_absent", again_text)
        self.assertIn("recette", blocked.calls)
        allowed = _Reads()
        passed, passed_text = self._capture([SHA], lecture=allowed, environ=waived)
        self.assertEqual(passed, 0)
        self.assertIn("reason=ok", passed_text)
        self.assertIn("recette", allowed.calls)

    def test_usage_rejects_any_extra_flag(self) -> None:
        flags = (["--sans-recette"], ["--skip-recette", SHA], [SHA.upper()], [], [SHA, SHA])
        for argv in flags:
            with self.subTest(argv=argv):
                lecture = _Reads()
                code, text = self._capture(argv, lecture=lecture)
                self.assertEqual(code, 1)
                self.assertIn("reason=usage", text)
                self.assertEqual(lecture.calls, [])
                self.assertEqual(lecture.writes, 0)

    def test_repository_values_are_not_logged(self) -> None:
        code, text = self._capture(
            [SHA],
            environ={"BRAIN_GITHUB_OWNER": HIDDEN, "BRAIN_GITHUB_REPOSITORY": "depot"},
        )
        self.assertEqual(code, 1)
        self.assertIn("reason=depot", text)
        _silence(text)

    def test_github_success_is_a_series_of_gets(self) -> None:
        transport = _Queue(_success())
        code, text = self._capture([SHA], environ=_env(), transport=transport)
        self.assertEqual(code, 0)
        self.assertIn("reason=ok", text)
        self.assertGreaterEqual(len(transport.calls), 5)
        self.assertTrue(all(method == "GET" for method, _path in transport.calls))
        _silence(text)
        self.assertTrue(all(SECRET not in path for _method, path in transport.calls))

    def test_github_refusal_is_not_a_missing_status(self) -> None:
        for code_http in (401, 403):
            with self.subTest(code_http=code_http):
                transport = _Queue([{"status": code_http, "body": f"{SECRET} {HIDDEN}"}])
                code, text = self._capture([SHA], environ=_env(), transport=transport)
                self.assertEqual(code, 1)
                self.assertIn("reason=refus", text)
                self.assertNotIn("reason=job_absent", text)
                self.assertNotIn("reason=recette_absent", text)
                self.assertEqual(transport.calls[0][0], "GET")
                _silence(text)

    def test_github_reports_absent_failed_and_pending(self) -> None:
        jobs = (
            (
                "job_absent",
                {"total_count": 1, "check_runs": [{"name": "autre", "status": "completed", "conclusion": "success"}]},
            ),
            (
                "job_echec",
                {"total_count": 1, "check_runs": [{"name": "test", "status": "completed", "conclusion": "failure"}]},
            ),
            (
                "job_attente",
                {"total_count": 1, "check_runs": [{"name": "test", "status": "queued", "conclusion": None}]},
            ),
        )
        for reason, checks in jobs:
            with self.subTest(reason=reason):
                replies = _success()
                replies[1] = checks
                transport = _Queue(replies)
                code, text = self._capture([SHA], environ=_env(), transport=transport)
                self.assertEqual(code, 1)
                self.assertIn(f"reason={reason}", text)
                self.assertTrue(all(method == "GET" for method, _path in transport.calls))
                _silence(text)
        for state, suffix in (
            ("failure", "echec"),
            ("error", "echec"),
            ("pending", "attente"),
            ("absent", "absent"),
        ):
            for context, prefix in ((CONTEXT, "verification"), (RECETTE_CONTEXT, "recette")):
                with self.subTest(prefix=prefix, state=state):
                    replies = _success()
                    statuses = _pair(context, state)
                    replies[2] = statuses
                    replies[3] = statuses
                    transport = _Queue(replies)
                    code, text = self._capture([SHA], environ=_env(), transport=transport)
                    self.assertEqual(code, 1)
                    self.assertIn(f"reason={prefix}_{suffix}", text)
                    _silence(text)

    def test_github_missing_directory_is_a_migration_gap(self) -> None:
        replies = _success()
        replies[-1] = {"status": 404, "body": f"{SECRET} {HIDDEN}"}
        transport = _Queue(replies)
        code, text = self._capture([SHA], environ=_env(), transport=transport)
        self.assertEqual(code, 1)
        self.assertIn("reason=migrations", text)
        self.assertTrue(all(method == "GET" for method, _path in transport.calls))
        _silence(text)

    def test_a_missing_token_is_a_fixed_reason(self) -> None:
        transport = _Queue([{"sha": SHA}])
        env = {"BRAIN_GITHUB_OWNER": "exemple", "BRAIN_GITHUB_REPOSITORY": "depot"}
        code, text = self._capture([SHA], environ=env, transport=transport)
        self.assertEqual(code, 1)
        self.assertIn("reason=jeton", text)
        self.assertNotIn("disponible", text)
        self.assertEqual(transport.calls, [])
        _silence(text)

    def test_the_command_name_is_controle(self) -> None:
        project = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
        self.assertIn('controle = "brain_core.controle:console"', project)
        lecture = _Reads()
        with patch("sys.argv", ["controle", SHA]):
            with patch("brain_core.controle._open", return_value=lecture):
                with self.assertRaises(SystemExit) as caught:
                    console()
        self.assertEqual(caught.exception.code, 0)
        self.assertEqual(lecture.calls, list(_READS))
        self.assertEqual(lecture.writes, 0)

    def test_the_installed_entry_reads_argv_and_environ(self) -> None:
        lecture = _Reads()
        seen: dict[str, str] = {}

        def opened(env: Mapping[str, str], transport: object) -> object:
            del transport
            seen["owner"] = str(env.get("BRAIN_GITHUB_OWNER", ""))
            return lecture

        env = {
            "BRAIN_GITHUB_OWNER": "exemple",
            "BRAIN_GITHUB_REPOSITORY": "depot",
            "GITHUB_TOKEN": SECRET,
        }
        with patch.dict(os.environ, env, clear=True):
            with patch("sys.argv", ["autre", SHA]):
                with patch("brain_core.controle._open", side_effect=opened):
                    with self.assertRaises(SystemExit) as caught:
                        console()
        self.assertEqual(caught.exception.code, 0)
        self.assertEqual(seen.get("owner"), "exemple")
        self.assertEqual(lecture.calls, list(_READS))

    def test_migration_names_follow_the_package_sequence(self) -> None:
        versions = assert_migration_names(_NAMES)
        self.assertEqual(versions, tuple(f"{index:04d}" for index in range(1, len(versions) + 1)))
        self.assertGreaterEqual(len(versions), 1)
        with self.assertRaises(MigrationError) as caught:
            assert_migration_names((HIDDEN,))
        self.assertNotIn("example.invalid", str(caught.exception))
        with self.assertRaises(MigrationError):
            assert_migration_names(())

    def _capture(
        self,
        argv: list[str],
        *,
        lecture: object | None = None,
        environ: Mapping[str, str] | None = None,
        transport: _Queue | None = None,
    ) -> tuple[int, str]:
        with self.assertLogs("brain_core.controle", level="INFO") as captured:
            code = main(argv, environ=environ, lecture=lecture, transport=transport)
        return code, "\n".join(captured.output)


def _env() -> dict[str, str]:
    return {
        "BRAIN_GITHUB_OWNER": "exemple",
        "BRAIN_GITHUB_REPOSITORY": "depot",
        "GITHUB_TOKEN": SECRET,
    }


def _pair(context: str, state: str) -> list[dict[str, str]]:
    if state == "absent":
        other = RECETTE_CONTEXT if context == CONTEXT else CONTEXT
        return [{"context": other, "state": "success"}]
    return [
        {"context": CONTEXT, "state": "success" if context != CONTEXT else state},
        {"context": RECETTE_CONTEXT, "state": "success" if context != RECETTE_CONTEXT else state},
    ]


def _success() -> list[object]:
    statuses = [
        {"context": CONTEXT, "state": "success", "target_url": HIDDEN},
        {"context": RECETTE_CONTEXT, "state": "success", "target_url": HIDDEN},
    ]
    checks = {
        "total_count": 1,
        "check_runs": [{"name": "test", "status": "completed", "conclusion": "success"}],
    }
    files = [{"name": name, "type": "file"} for name in _NAMES]
    return [{"sha": SHA}, checks, statuses, statuses, files]


def _env_keys(tree: ast.AST) -> list[str]:
    found: list[str] = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Attribute):
            continue
        if node.func.attr != "get" or not isinstance(node.func.value, ast.Name):
            continue
        if node.func.value.id != "env" or not node.args or not isinstance(node.args[0], ast.Name):
            continue
        found.append(node.args[0].id)
    return found


def _function(tree: ast.AST, name: str) -> ast.FunctionDef:
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef) and node.name == name:
            return node
    raise AssertionError(name)


def _invoke_literals(fn: ast.AST) -> list[object]:
    found: list[object] = []
    for node in ast.walk(fn):
        if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Name):
            continue
        if node.func.id != "_invoke" or len(node.args) < 2 or not isinstance(node.args[1], ast.Constant):
            continue
        found.append(node.args[1].value)
    return found


def _invoke_named(fn: ast.AST, label: str) -> ast.Call:
    for node in ast.walk(fn):
        if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Name):
            continue
        if node.func.id != "_invoke" or len(node.args) < 2:
            continue
        if isinstance(node.args[1], ast.Constant) and node.args[1].value == label:
            return node
    raise AssertionError(label)


def _parents(root: ast.AST) -> dict[ast.AST, ast.AST]:
    found: dict[ast.AST, ast.AST] = {}
    for node in ast.walk(root):
        for child in ast.iter_child_nodes(node):
            found[child] = node
    return found


def _under_if(parents: dict[ast.AST, ast.AST], node: ast.AST) -> bool:
    current: ast.AST | None = node
    while current is not None:
        current = parents.get(current)
        if isinstance(current, ast.If):
            return True
    return False
