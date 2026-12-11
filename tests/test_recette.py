"""Recette : faux client, verdict, et refus avant toute modification."""

from __future__ import annotations

import json
import os
import shutil
import tempfile
import unittest
from collections.abc import Mapping
from pathlib import Path
from unittest.mock import patch

from brain_core.depot import ALLOWED_REPOSITORIES_ENV
from brain_core.forge.github import RECETTE_CONTEXT, GitHubForge
from brain_core.forge.ports import ForgeError
from brain_core.recette import (
    RecetteUnavailable,
    RecetteUnreadable,
    _GitHubView,
    _open_client,
    _open_status,
    console,
    main,
    publish,
    publier,
)
from brain_core.statut import CONTEXT


ROOT = Path(__file__).resolve().parents[1]
SHA_A = "a" * 40
SHA_B = "b" * 40
SECRET = "jeton-factice"  # nosec B105 # valeur factice
OWNER = "alpha"
REPO = "beta"
_REAL = "delta"


_RECETTE = "BRAIN_RECETTE_REPOSITORY"
_TOKEN_ENV = "BRAIN_RECETTE_TOKEN"  # nosec B105 # nom de variable
_SHA_ENV = "BRAIN_RECETTE_SHA"
_RECIPE = "jeton-recette"  # nosec B105 # valeur factice
_STATUS = "jeton-statut"  # nosec B105 # valeur factice


def _env(*, allowed: bool = True, prod: bool = False, recette: bool | None = None) -> dict[str, str]:
    values = {
        "BRAIN_GITHUB_OWNER": OWNER,
        "BRAIN_GITHUB_REPOSITORY": _REAL,
        "BRAIN_PROJECT_ENV": "prod" if prod else "staging",
        _SHA_ENV: SHA_A,
    }
    if allowed:
        values[ALLOWED_REPOSITORIES_ENV] = f"{OWNER}/{REPO}"
    use_recette = allowed and not prod if recette is None else recette
    if use_recette:
        values[_RECETTE] = f"{OWNER}/{REPO}"
    return values


def _canonical(sha: str = SHA_A, ecarts: list[str] | None = None) -> str:
    payload = {"ecarts": [] if ecarts is None else ecarts, "scenario": "passage", "sha": sha}
    return json.dumps(payload, ensure_ascii=True, sort_keys=True)


def _file(work: Path, text: str) -> None:
    (work / "recette-verdict.json").write_text(text, encoding="utf-8")


def _scenario() -> dict[str, object]:
    return {
        "version": 1,
        "nom": "passage",
        "depart": {
            "issues": [{"number": 4, "state": "open", "labels": ["refus"]}],
            "pulls": [{"number": 8, "state": "open", "head": SHA_A}],
        },
        "attentes": {
            "decisions": ["refus"],
            "statuts": ["success"],
            "journal": ["cycle"],
        },
        "cas": [
            {"id": "refus", "attendu": "refus"},
            {"id": "plafonds", "attendu": "plafond"},
            {"id": "issue-illisible", "attendu": "illisible"},
        ],
    }


def _accepted_scenario() -> dict[str, object]:
    body = _scenario()
    attentes = body["attentes"]
    if isinstance(attentes, dict):
        attentes["decisions"] = ["accepte"]
    return body


def _readable_scenario() -> dict[str, object]:
    body = _scenario()
    cases = body["cas"]
    if isinstance(cases, list):
        body["cas"] = [
            {"id": "issue-illisible", "attendu": "lisible"} if item.get("id") == "issue-illisible" else item
            for item in cases
            if isinstance(item, dict)
        ]
    return body


def _document_scenario() -> dict[str, object]:
    return {
        "nom": "passage",
        "cas": [
            {"id": "refus", "attendu": "refus"},
            {"id": "plafonds", "attendu": "plafond"},
            {"id": "issue-illisible", "attendu": "illisible"},
        ],
    }


class _Issue:
    def __init__(self, number: int, state: str, labels: tuple[str, ...]) -> None:
        self.number = number
        self.state = state
        self.labels = labels


class _Pull:
    def __init__(self, number: int, sha: str, merged: bool, state: str | None = None) -> None:
        self.number = number
        self.sha = sha
        self.merged = merged
        self.state = state if state in {"open", "closed"} else ("closed" if merged else "open")


class _Store:
    def __init__(self) -> None:
        self.writes: list[tuple[object, ...]] = []
        self.status_puts: list[tuple[str, str]] = []
        self.recette_states: dict[str, str] = {}
        self.issue_state = "closed"
        self.labels = ("refus",)
        self.pulls = [_Pull(8, SHA_A, False)]

    def main_head(self) -> str:
        return SHA_A

    def current_status(self, sha: str) -> str:
        del sha
        return "success"

    def recette_status(self, sha: str) -> str:
        return self.recette_states.get(sha, "absent")

    def put_recette(self, sha: str, state: str) -> str:
        self.status_puts.append((sha, state))
        self.recette_states[sha] = state
        return "ok"

    def list_issues(self, *, state: str = "open") -> list[_Issue]:
        del state
        return [_Issue(4, self.issue_state, self.labels)]

    def get_issue(self, number: int) -> None:
        del number
        raise RecetteUnreadable()

    def agent_pulls(self) -> list[_Pull]:
        return self.pulls

    def read_comments(self, number: int) -> list[dict[str, str]]:
        del number
        return [{"body": "cycle"}, {"body": "Note secrete"}]

    def write_issue(self, number: int, state: str, labels: tuple[str, ...]) -> str:
        self.writes.append(("issue", number, state, labels))
        self.issue_state = state
        self.labels = labels
        return "ok"

    def write_pull(self, number: int, state: str) -> str:
        self.writes.append(("pull", number, state))
        for item in self.pulls:
            if item.number == number:
                item.state = state
                item.merged = state == "closed"
        return "ok"


class _Client:
    def __init__(self) -> None:
        self.calls: list[str] = []
        self.writes = 0
        self.fail_head = 0
        self.secret_error = False
        self.heads = [SHA_A, SHA_A]
        self._index = 0
        self.decision_codes = ("refus",)
        self.status_codes = ("success",)
        self.journal_codes = ("cycle",)
        self.unreadable = True
        self.live_issues: tuple[tuple[int, str, tuple[str, ...]], ...] = ((4, "open", ()),)
        self.live_pulls: tuple[tuple[int, str, str], ...] = ((8, "open", SHA_A),)

    def head(self) -> str:
        self.calls.append("head")
        if self.fail_head:
            self.fail_head -= 1
            if self.secret_error:
                raise ForgeError(SECRET)
            raise RecetteUnavailable()
        if self._index >= len(self.heads):
            return self.heads[-1]
        value = self.heads[self._index]
        self._index += 1
        return value

    def decisions(self) -> tuple[str, ...]:
        self.calls.append("decisions")
        return self.decision_codes

    def statuses(self, sha: str) -> tuple[str, ...]:
        del sha
        self.calls.append("statuses")
        return self.status_codes

    def journal(self) -> tuple[str, ...]:
        self.calls.append("journal")
        return self.journal_codes

    def issue(self, number: int) -> None:
        del number
        self.calls.append("issue")
        if self.secret_error:
            raise ForgeError(SECRET)
        if self.unreadable:
            raise RecetteUnreadable()

    def restore(
        self,
        issues: tuple[tuple[int, str, tuple[str, ...]], ...],
        pulls: tuple[tuple[int, str, str], ...],
    ) -> None:
        self.calls.append("restore")
        if self.live_issues == issues and self.live_pulls == pulls:
            return
        self.writes += 1
        self.live_issues = issues
        self.live_pulls = pulls


class _Boom:
    def __getattr__(self, name: str) -> object:
        del name
        raise AssertionError(SECRET)


class _Router:
    def __init__(self) -> None:
        self.patches: list[tuple[str, object]] = []

    def __call__(self, request: object) -> object:
        method = str(getattr(request, "method", ""))
        path = str(getattr(request, "path", ""))
        if method == "PATCH":
            self.patches.append((path, getattr(request, "json_body", None)))
            return {"status": 502, "body": SECRET}
        if path.endswith("/timeline"):
            return []
        if path.endswith("/commits/main"):
            return {"sha": SHA_A}
        if path.endswith("/comments"):
            return [{"body": "cycle"}]
        if path.endswith("/statuses"):
            return [{"context": CONTEXT, "state": "success"}]
        if path.endswith("/pulls"):
            return [
                {"number": 8, "state": "closed", "merged": False, "head": {"ref": "mission/8", "sha": SHA_B}},
                {"number": 9, "state": "closed", "merged": False, "head": {"ref": "mission/9", "sha": SHA_B}},
            ]
        if path.endswith("/issues/4") or path.endswith("/issues"):
            return _raw_issue() if path.endswith("/issues/4") else [_raw_issue()]
        return {"status": 500, "body": SECRET}


_FICHE = (
    "### CRITÈRES D'ACCEPTATION\nun critère\n"
    "### FICHIERS CONCERNÉS\npaquet/exemple.py\n"
    "### HORS PÉRIMÈTRE\nhors de ce lot\n"
    "### TESTS ATTENDUS\npytest du lot"
)
_VALID_BRIEF = "### OBJECTIF\nfaire\n### FINI QUAND\ntermine\n### JAMAIS\nrien\n" + _FICHE


class _BriefTransport:
    def __init__(self, body: str, labels: tuple[str, ...], *, fail: str = "") -> None:
        self.body = body
        self.labels = labels
        self.fail = fail

    def __call__(self, request: object) -> object:
        path = str(getattr(request, "path", ""))
        if path.endswith("/timeline"):
            return []
        if self.fail == "list" and path.endswith("/issues"):
            return {"status": 500, "body": SECRET}
        if self.fail == "issue" and "/issues/" in path and not path.endswith("/comments"):
            return {"status": 500, "body": SECRET}
        if path.endswith("/commits/main"):
            return {"sha": SHA_A}
        if path.endswith("/comments"):
            return []
        if path.endswith("/statuses"):
            return [{"context": CONTEXT, "state": "success"}]
        if path.endswith("/pulls"):
            return []
        if path.endswith("/issues"):
            return [self._row()]
        if "/issues/" in path:
            return self._row()
        return {"status": 500, "body": SECRET}

    def _row(self) -> dict[str, object]:
        return {
            "number": 4,
            "title": "sujet",
            "state": "open",
            "user": {"login": "alice"},
            "labels": [{"name": label} for label in self.labels],
            "body": self.body,
        }


def _label_scenario() -> dict[str, object]:
    return {
        "nom": "passage",
        "cas": [
            {"id": "refus", "attendu": "absent"},
            {"id": "plafonds", "attendu": "plafond"},
            {"id": "issue-illisible", "attendu": "illisible"},
        ],
    }


def _raw_issue() -> dict[str, object]:
    return {
        "number": 4,
        "title": "sujet",
        "state": "open",
        "user": {"login": "alice"},
        "labels": [{"name": "refus"}],
    }


class _Launch:
    def __init__(self) -> None:
        self.calls = 0

    def launch(self) -> None:
        self.calls += 1


class _Marker(_Client):
    def __init__(self) -> None:
        super().__init__()
        self.puts: list[tuple[str, str]] = []
        self.answers: list[str] = []
        self.states: dict[str, str] = {}
        self.fail_put = False

    def recette_status(self, sha: str) -> str:
        self.calls.append("recette_status")
        return self.states.get(sha, "absent")

    def put_recette(self, sha: str, state: str) -> str:
        self.calls.append("put_recette")
        self.puts.append((sha, state))
        if self.fail_put:
            raise ForgeError(SECRET)
        answer = self.answers.pop(0) if self.answers else "ok"
        if answer == "ok":
            self.states[sha] = state
        return answer


class _StatusTransport:
    def __init__(self, answers: list[object]) -> None:
        self.answers = answers
        self.calls: list[tuple[str, str, object]] = []

    def __call__(self, request: object) -> object:
        method = str(getattr(request, "method", ""))
        path = str(getattr(request, "path", ""))
        body = getattr(request, "json_body", None)
        self.calls.append((method, path, body))
        if not self.answers:
            return {"status": 500, "message": SECRET}
        return self.answers.pop(0)


class TestRecette(unittest.TestCase):
    def test_a_matching_run_writes_the_verdict_and_restores_once(self) -> None:
        client = _Client()
        client.live_issues = ((4, "closed", ()),)
        work = self._work()
        launch = _Launch()
        code = self._invoke(work, client, extra=(), launch=launch)
        payload = self._payload(work)
        self.assertEqual(code, 0)
        self.assertEqual(payload, {"ecarts": [], "scenario": "passage", "sha": SHA_A})
        self.assertEqual(client.writes, 1)
        self.assertEqual(launch.calls, 0)
        self.assertNotIn(SECRET, (work / "recette-verdict.json").read_text(encoding="utf-8"))
        again = self._invoke(work, client, extra=(), launch=launch)
        self.assertEqual(again, 0)
        self.assertEqual(client.writes, 1)

    def test_refusal_and_a_prod_without_the_list_do_not_touch_the_client(self) -> None:
        refused = _scenario()
        refused["attentes"] = {"decisions": ["refus"], "statuts": [], "journal": []}
        for values in (
            _env(allowed=False),
            _env(allowed=False, prod=True),
            _env(allowed=True) | {ALLOWED_REPOSITORIES_ENV: "mauvais"},
        ):
            with self.subTest(env=values.get("BRAIN_PROJECT_ENV")):
                work = self._work(refused)
                code = main(
                    ["--scenario", "scenario.json", "--cycles", "1"],
                    environ=values,
                    client=_Boom(),
                    cwd=work,
                    client_factory=self._factory,
                )
                payload = self._payload(work)
                text = json.dumps(payload)
                self.assertEqual(code, 1)
                self.assertEqual(payload["ecarts"], ["verrou"])
                self.assertEqual(payload["sha"], "")
                self.assertNotIn("lisible", text)
                self.assertNotIn("issue-illisible", text)
                self.assertNotIn(SECRET, text)
                self.assertNotIn(OWNER, text)
                self.assertNotIn(REPO, text)

    def test_the_ceiling_holds_until_the_flag(self) -> None:
        held = _Launch()
        work = self._work()
        code = self._invoke(work, _Client(), extra=(), launch=held)
        self.assertEqual(code, 0)
        self.assertEqual(held.calls, 0)
        launched = _Launch()
        other = self._work()
        flagged = self._invoke(other, _Client(), extra=("--lancer",), launch=launched)
        self.assertEqual(flagged, 1)
        self.assertEqual(launched.calls, 1)
        self.assertEqual(self._payload(other)["ecarts"], ["plafonds"])

    def test_a_forge_error_on_an_issue_is_not_success(self) -> None:
        client = _Client()
        client.secret_error = True
        work = self._work()
        code = self._invoke(work, client, extra=(), launch=None)
        text = (work / "recette-verdict.json").read_text(encoding="utf-8")
        self.assertEqual(code, 2)
        self.assertNotEqual(code, 0)
        self.assertEqual(client.calls.count("issue"), 3)
        self.assertNotIn("restore", client.calls)
        self.assertNotIn(SECRET, text)
        self.assertNotIn("illisible", text)

    def test_an_invalid_brief_with_the_exact_label_is_unreadable(self) -> None:
        transport = _BriefTransport("pas un brief", ("illisible",))
        forge = GitHubForge(owner=OWNER, repo=REPO, transport=transport, token=SECRET)
        work = self._work(_label_scenario())
        code = self._invoke(work, _GitHubView(forge), extra=(), launch=None)
        self.assertEqual(code, 0)
        self.assertEqual(self._payload(work)["ecarts"], [])
        self.assertNotIn("pas un brief", (work / "recette-verdict.json").read_text(encoding="utf-8"))

    def test_a_valid_brief_or_another_label_stays_readable(self) -> None:
        cases = (
            _BriefTransport(_VALID_BRIEF, ("illisible",)),
            _BriefTransport("pas un brief", ("autre",)),
            _BriefTransport("pas un brief", ("Illisible",)),
        )
        for transport in cases:
            with self.subTest(labels=transport.labels, body=transport.body):
                forge = GitHubForge(owner=OWNER, repo=REPO, transport=transport, token=SECRET)
                work = self._work(_label_scenario())
                code = self._invoke(work, _GitHubView(forge), extra=(), launch=None)
                self.assertEqual(code, 1)
                self.assertNotEqual(code, 2)
                self.assertEqual(self._payload(work)["ecarts"], ["issue-illisible"])

    def test_a_real_forge_error_stays_indeterminate(self) -> None:
        listed = _label_scenario()
        listed["depart"] = {"issues": [{"number": 4, "state": "open", "labels": []}], "pulls": []}
        transport = _BriefTransport("pas un brief", ("illisible",), fail="issue")
        forge = GitHubForge(owner=OWNER, repo=REPO, transport=transport, token=SECRET)
        work = self._work(listed)
        code = self._invoke(work, _GitHubView(forge), extra=(), launch=None)
        text = (work / "recette-verdict.json").read_text(encoding="utf-8")
        self.assertEqual(code, 2)
        self.assertEqual(self._payload(work)["ecarts"], ["indetermine"])
        self.assertNotIn("pas un brief", text)
        self.assertNotIn(SECRET, text)
        broken = _BriefTransport("pas un brief", ("illisible",), fail="list")
        other = self._work(_label_scenario())
        opened = GitHubForge(owner=OWNER, repo=REPO, transport=broken, token=SECRET)
        failed = self._invoke(other, _GitHubView(opened), extra=(), launch=None)
        failed_text = (other / "recette-verdict.json").read_text(encoding="utf-8")
        self.assertEqual(failed, 2)
        self.assertEqual(self._payload(other)["ecarts"], ["indetermine"])
        self.assertNotIn("illisible", failed_text)
        self.assertNotIn(SECRET, failed_text)

    def test_an_authorized_refusal_is_read_from_the_produced_decision(self) -> None:
        store = _Store()
        view = _GitHubView(store)
        work = self._work()
        code = self._invoke(work, view, extra=(), launch=None)
        text = (work / "recette-verdict.json").read_text(encoding="utf-8")
        self.assertEqual(code, 0)
        self.assertEqual(self._payload(work)["ecarts"], [])
        self.assertEqual(len(store.writes), 1)
        self.assertEqual(store.writes[0][0], "issue")
        self.assertNotIn("accepte", text)
        self.assertNotIn(SECRET, text)
        self.assertNotIn("Note secrete", text)
        again = self._invoke(work, view, extra=(), launch=None)
        self.assertEqual(again, 0)
        self.assertEqual(len(store.writes), 1)
        accepted = _Client()
        accepted.decision_codes = ("accepte",)
        other = self._work(_accepted_scenario())
        gap = self._invoke(other, accepted, extra=(), launch=None)
        self.assertEqual(gap, 1)
        self.assertEqual(self._payload(other)["ecarts"], ["refus"])

    def test_a_patch_does_not_change_the_head(self) -> None:
        store = _Store()
        store.issue_state = "open"
        store.labels = ("refus",)
        store.pulls = [_Pull(8, SHA_B, False, "closed"), _Pull(9, SHA_A, False, "open")]
        view = _GitHubView(store)
        work = self._work()
        code = self._invoke(work, view, extra=(), launch=None)
        text = (work / "recette-verdict.json").read_text(encoding="utf-8")
        self.assertEqual(code, 1)
        self.assertEqual(self._payload(work)["ecarts"], ["tete"])
        self.assertEqual(store.writes, [("pull", 8, "open")])
        self.assertEqual(store.pulls[0].sha, SHA_B)
        self.assertEqual(store.pulls[0].state, "open")
        self.assertNotIn(SHA_B, text)
        self.assertTrue(all(item[1] != 9 for item in store.writes))

    def test_a_closed_unmerged_pull_keeps_its_state(self) -> None:
        store = _Store()
        store.issue_state = "open"
        store.labels = ("refus",)
        store.pulls = [_Pull(8, SHA_A, False, "closed")]
        body = _scenario()
        depart = body["depart"]
        self.assertIsInstance(depart, dict)
        if isinstance(depart, dict):
            pulls = depart["pulls"]
            self.assertIsInstance(pulls, list)
            if isinstance(pulls, list) and isinstance(pulls[0], dict):
                pulls[0]["state"] = "closed"
        work = self._work(body)
        code = self._invoke(work, _GitHubView(store), extra=(), launch=None)
        self.assertEqual(code, 0)
        self.assertEqual(store.writes, [])
        self.assertEqual(store.pulls[0].state, "closed")
        self.assertFalse(store.pulls[0].merged)

    def test_foreign_labels_stay(self) -> None:
        store = _Store()
        store.labels = ("refus", "externe")
        view = _GitHubView(store)
        work = self._work()
        code = self._invoke(work, view, extra=(), launch=None)
        self.assertEqual(code, 0)
        self.assertEqual(len(store.writes), 1)
        labels = store.writes[0][3]
        self.assertIsInstance(labels, tuple)
        if isinstance(labels, tuple):
            self.assertIn("externe", labels)
            self.assertIn("refus", labels)
        self.assertIn("externe", store.labels)

    def test_the_lock_refuses_prod_a_missing_name_and_a_different_target(self) -> None:
        spaced = _env(allowed=True, recette=True)
        spaced["BRAIN_PROJECT_ENV"] = " prod"
        upper = _env(allowed=True, recette=True)
        upper["BRAIN_PROJECT_ENV"] = "PROD"
        listed = _env(allowed=True)
        listed[ALLOWED_REPOSITORIES_ENV] = "gamma/delta"
        equal = _env(allowed=True, recette=False)
        equal[ALLOWED_REPOSITORIES_ENV] = f"{OWNER}/{_REAL}"
        equal[_RECETTE] = f"{OWNER}/{_REAL}"
        cases = (
            _env(allowed=True, prod=True, recette=True),
            _env(allowed=True, recette=False),
            _env(allowed=True) | {_RECETTE: f"{OWNER}/gamma"},
            spaced,
            upper,
            listed,
            equal,
        )
        for values in cases:
            with self.subTest(prod=values.get("BRAIN_PROJECT_ENV"), named=values.get(_RECETTE, "")):
                work = self._work()
                code = main(
                    ["--scenario", "scenario.json", "--cycles", "1"],
                    environ=values,
                    client=_Boom(),
                    cwd=work,
                    client_factory=self._factory,
                )
                text = json.dumps(self._payload(work))
                self.assertEqual(code, 1)
                self.assertEqual(self._payload(work)["ecarts"], ["verrou"])
                self.assertNotIn(OWNER, text)
                self.assertNotIn(REPO, text)
                self.assertNotIn("gamma", text)
                self.assertNotIn("delta", text)
                self.assertNotIn(" prod", text)
                self.assertNotIn("PROD", text)

    def test_an_http_error_on_restore_is_not_success(self) -> None:
        transport = _Router()
        forge = GitHubForge(owner=OWNER, repo=REPO, transport=transport, token="essai")  # nosec B106 # valeur factice
        view = _GitHubView(forge)
        work = self._work(_readable_scenario())
        code = self._invoke(work, view, extra=(), launch=None)
        text = (work / "recette-verdict.json").read_text(encoding="utf-8")
        self.assertNotEqual(code, 0)
        self.assertEqual(code, 2)
        self.assertEqual(len(transport.patches), 3)
        paths = {path for path, _body in transport.patches}
        self.assertEqual(paths, {f"/repos/{OWNER}/{REPO}/pulls/8"})
        expected = {"state": "open"}
        self.assertEqual([body for _path, body in transport.patches], [expected, expected, expected])
        self.assertNotIn(SHA_B, text)
        self.assertNotIn(SECRET, text)

    def test_the_document_scenario_is_accepted(self) -> None:
        work = self._work(_document_scenario())
        code = self._invoke(work, _Client(), extra=(), launch=None)
        self.assertNotEqual(code, 2)
        self.assertNotIn("scenario", self._payload(work)["ecarts"])

    def test_a_readable_issue_is_a_gap(self) -> None:
        client = _Client()
        client.unreadable = False
        work = self._work()
        code = self._invoke(work, client, extra=(), launch=None)
        text = (work / "recette-verdict.json").read_text(encoding="utf-8")
        self.assertEqual(code, 1)
        self.assertEqual(self._payload(work)["ecarts"], ["issue-illisible"])
        self.assertNotIn(SECRET, text)

    def test_a_moving_head_and_three_failures_stay_indeterminate(self) -> None:
        moving = _Client()
        moving.heads = [SHA_A, SHA_B]
        moving.secret_error = True
        work = self._work()
        code = self._invoke(work, moving, extra=(), launch=None)
        text = (work / "recette-verdict.json").read_text(encoding="utf-8")
        self.assertEqual(code, 2)
        self.assertEqual(self._payload(work)["sha"], SHA_A)
        self.assertNotIn(SHA_B, text)
        self.assertNotIn("restore", moving.calls)
        self.assertNotIn(SECRET, text)
        failed = _Client()
        failed.fail_head = 5
        failed.secret_error = True
        other = self._work()
        exhausted = self._invoke(other, failed, extra=(), launch=None)
        failed_text = (other / "recette-verdict.json").read_text(encoding="utf-8")
        self.assertEqual(exhausted, 2)
        self.assertEqual(failed.calls.count("head"), 3)
        self.assertNotIn(SECRET, failed_text)
        self.assertNotIn("restore", failed.calls)

    def test_an_absolute_or_escaping_verdict_is_not_opened(self) -> None:
        work = self._work()
        absolute = work / "absolu.json"
        code = self._invoke(work, _Client(), extra=("--verdict", str(absolute)), launch=None)
        self.assertEqual(code, 1)
        self.assertFalse(absolute.exists())
        self.assertEqual(self._payload(work)["ecarts"], ["chemin_verdict"])
        nested = work / "travail"
        nested.mkdir()
        (nested / "scenario.json").write_text((work / "scenario.json").read_text(encoding="utf-8"), encoding="utf-8")
        outside = work / "recette-dehors.json"
        escaped = self._invoke(
            nested,
            _Client(),
            extra=("--verdict", "../recette-dehors.json"),
            launch=None,
        )
        self.assertEqual(escaped, 1)
        self.assertFalse(outside.exists())
        self.assertEqual(self._payload(nested)["ecarts"], ["chemin_verdict"])

    def test_a_bad_scenario_and_a_missed_journal_code_are_gaps(self) -> None:
        work = self._work()
        (work / "scenario.json").write_text(
            json.dumps({"version": 1, "nom": "passage", "cas": [{"id": "refus", "attendu": SECRET}]}),
            encoding="utf-8",
        )
        code = main(
            ["--scenario", "scenario.json", "--cycles", "1"],
            environ=_env(),
            client=_Boom(),
            cwd=work,
        )
        text = (work / "recette-verdict.json").read_text(encoding="utf-8")
        self.assertEqual(code, 1)
        self.assertEqual(json.loads(text)["ecarts"], ["scenario"])
        self.assertNotIn(SECRET, text)
        client = _Client()
        client.journal_codes = ("autre",)
        other = self._work()
        missed = self._invoke(other, client, extra=(), launch=None)
        self.assertEqual(missed, 1)
        self.assertEqual(self._payload(other)["ecarts"], ["journal"])
        self.assertNotIn("autre", (other / "recette-verdict.json").read_text(encoding="utf-8"))

    def test_the_run_does_not_post_and_publication_posts_success_once(self) -> None:
        client = _Marker()
        work = self._work()
        first = self._invoke(work, client, extra=(), launch=None)
        self.assertEqual(first, 0)
        self.assertEqual(client.puts, [])
        with self.assertLogs("brain_core.recette", level="INFO") as captured:
            posted = publish([], environ=_env(), client=client, cwd=work)
        self.assertEqual(posted, 0)
        self.assertEqual(client.puts, [(SHA_A, "success")])
        self.assertIn("statut_success", " ".join(captured.output))
        self.assertNotIn(_RECIPE, " ".join(captured.output))
        with self.assertLogs("brain_core.recette", level="INFO") as again:
            second = publish([], environ=_env(), client=client, cwd=work)
        self.assertEqual(second, 0)
        self.assertEqual(client.puts, [(SHA_A, "success")])
        self.assertIn("statut_idempotent", " ".join(again.output))

    def test_a_gap_and_an_indeterminate_run_are_not_published(self) -> None:
        readable = _Marker()
        readable.unreadable = False
        work = self._work()
        code = self._invoke(work, readable, extra=(), launch=None)
        self.assertEqual(code, 1)
        self.assertEqual(readable.puts, [])
        with self.assertLogs("brain_core.recette", level="WARNING") as captured:
            refused = publish([], environ=_env(), client=readable, cwd=work)
        self.assertEqual(refused, 1)
        self.assertEqual(readable.puts, [])
        self.assertIn("statut_ecart", " ".join(captured.output))
        broken = _Marker()
        broken.secret_error = True
        other = self._work()
        indeterminate = self._invoke(other, broken, extra=(), launch=None)
        self.assertEqual(indeterminate, 2)
        self.assertEqual(self._payload(other)["ecarts"], ["indetermine"])
        self.assertEqual(broken.puts, [])
        with self.assertLogs("brain_core.recette", level="WARNING") as captured:
            blocked = publish([], environ=_env(), client=broken, cwd=other)
        self.assertEqual(blocked, 1)
        self.assertEqual(broken.puts, [])
        self.assertIn("statut_ecart", " ".join(captured.output))
        self.assertNotIn(SECRET, " ".join(captured.output))

    def test_permission_and_retry_do_not_leak(self) -> None:
        refused = _Marker()
        refused.answers = ["permission"]
        work = self._work(_document_scenario())
        _file(work, _canonical())
        with self.assertLogs("brain_core.recette", level="WARNING") as captured:
            code = publish([], environ=_env(), client=refused, cwd=work)
        text = " ".join(captured.output)
        self.assertEqual(code, 1)
        self.assertEqual(refused.puts, [(SHA_A, "success")])
        self.assertEqual(refused.states, {})
        self.assertIn("statut_permission", text)
        self.assertNotIn(SECRET, text)
        exhausted = _Marker()
        exhausted.fail_put = True
        other = self._work(_document_scenario())
        _file(other, _canonical())
        with self.assertLogs("brain_core.recette", level="WARNING") as captured:
            retried = publish([], environ=_env(), client=exhausted, cwd=other)
        text = " ".join(captured.output)
        self.assertEqual(retried, 2)
        self.assertEqual(len(exhausted.puts), 3)
        self.assertIn("statut_retry", text)
        self.assertNotIn(SECRET, text)
        self.assertNotIn("statut_success", text)

    def test_a_changed_sha_is_not_marked_as_the_head(self) -> None:
        moved = _Marker()
        moved.heads = [SHA_A, SHA_B]
        work = self._work()
        with self.assertLogs("brain_core.recette", level="WARNING") as captured:
            code = self._invoke(work, moved, extra=(), launch=None)
        text = " ".join(captured.output)
        self.assertEqual(code, 2)
        self.assertEqual(self._payload(work)["sha"], SHA_A)
        self.assertEqual(self._payload(work)["ecarts"], ["indetermine"])
        self.assertEqual(moved.puts, [])
        self.assertNotIn("recette_status", moved.calls)
        self.assertNotIn("put_recette", moved.calls)
        self.assertNotIn(SHA_B, text)
        self.assertNotIn(SHA_B, (work / "recette-verdict.json").read_text(encoding="utf-8"))
        self.assertNotIn(SECRET, text)
        during = _Marker()
        during.heads = [SHA_A, SHA_B]
        other = self._work()
        with self.assertLogs("brain_core.recette", level="WARNING") as captured:
            shifted = self._invoke(other, during, extra=(), launch=None)
        text = " ".join(captured.output)
        self.assertEqual(shifted, 2)
        self.assertEqual(self._payload(other)["sha"], SHA_A)
        self.assertEqual(during.puts, [])
        self.assertNotIn("put_recette", during.calls)
        self.assertIn("indetermine", text)
        self.assertNotIn("statut_avance", text)
        self.assertNotIn(SHA_B, text)

    def test_an_unreadable_or_falsifiable_verdict_is_not_published(self) -> None:
        client = _Marker()
        garbage = self._work(_document_scenario())
        (garbage / "recette-verdict.json").write_text("{", encoding="utf-8")
        with self.assertLogs("brain_core.recette", level="WARNING") as captured:
            code = publish([], environ=_env(), client=client, cwd=garbage)
        text = " ".join(captured.output)
        self.assertEqual(code, 1)
        self.assertEqual(client.puts, [])
        self.assertIn("statut_illisible", text)
        self.assertNotIn(SECRET, text)
        forged = self._work(_document_scenario())
        body = json.loads(_canonical())
        body["note"] = "ajoute"
        (forged / "recette-verdict.json").write_text(
            json.dumps(body, ensure_ascii=True, sort_keys=True),
            encoding="utf-8",
        )
        with self.assertLogs("brain_core.recette", level="WARNING") as captured:
            falsified = publish([], environ=_env(), client=client, cwd=forged)
        text = " ".join(captured.output)
        self.assertEqual(falsified, 1)
        self.assertEqual(client.puts, [])
        self.assertIn("statut_illisible", text)
        pretty = self._work(_document_scenario())
        (pretty / "recette-verdict.json").write_text(_canonical() + "\n", encoding="utf-8")
        spaced = publish([], environ=_env(), client=client, cwd=pretty)
        self.assertEqual(spaced, 1)
        self.assertEqual(client.puts, [])

    def test_prod_refuses_before_any_status(self) -> None:
        client = _Marker()
        work = self._work()
        code = main(
            ["--scenario", "scenario.json", "--cycles", "1"],
            environ=_env(prod=True),
            client=client,
            cwd=work,
        )
        self.assertEqual(code, 1)
        self.assertEqual(self._payload(work)["ecarts"], ["verrou"])
        self.assertEqual(client.calls, [])
        self.assertEqual(client.puts, [])
        _file(work, _canonical())
        with self.assertLogs("brain_core.recette", level="WARNING") as captured:
            refused = publish([], environ=_env(prod=True, recette=True), client=client, cwd=work)
        text = " ".join(captured.output)
        self.assertEqual(refused, 1)
        self.assertEqual(client.puts, [])
        self.assertIn("statut_refus", text)
        self.assertNotIn(SECRET, text)
        self.assertNotIn(OWNER, text)
        self.assertNotIn(REPO, text)
        self.assertNotIn(_REAL, text)

    def test_publication_refuses_when_the_sha_is_not_main(self) -> None:
        client = _Marker()
        client.heads = [SHA_B]
        work = self._work(_document_scenario())
        _file(work, _canonical())
        with self.assertLogs("brain_core.recette", level="WARNING") as captured:
            code = publish([], environ=_env(), client=client, cwd=work)
        text = " ".join(captured.output)
        self.assertEqual(code, 1)
        self.assertEqual(client.puts, [])
        self.assertIn("statut_avance", text)
        self.assertNotIn(SHA_B, text)
        self.assertNotIn(SECRET, text)

    def test_publication_rereads_the_verdict_sha(self) -> None:
        client = _Marker()
        client.heads = [SHA_B]
        work = self._work(_document_scenario())
        _file(work, _canonical(SHA_A))
        env = _env()
        env[_SHA_ENV] = SHA_B
        with self.assertLogs("brain_core.recette", level="WARNING") as captured:
            code = publish([], environ=env, client=client, cwd=work)
        text = " ".join(captured.output)
        self.assertEqual(code, 1)
        self.assertEqual(client.puts, [])
        self.assertIn("statut_avance", text)
        self.assertNotIn(SHA_B, text)
        self.assertNotIn(SECRET, text)
        other = _Marker()
        other.heads = [SHA_B]
        again = self._work(_document_scenario())
        _file(again, _canonical(SHA_B))
        later = _env()
        later[_SHA_ENV] = SHA_A
        posted = publish([], environ=later, client=other, cwd=again)
        self.assertEqual(posted, 0)
        self.assertEqual(other.puts, [(SHA_B, "success")])

    def test_the_recipe_repository_must_not_name_the_real_one(self) -> None:
        client = _Marker()
        work = self._work(_document_scenario())
        _file(work, _canonical())
        env = _env(recette=False)
        env[ALLOWED_REPOSITORIES_ENV] = f"{OWNER}/{_REAL}"
        env[_RECETTE] = f"{OWNER}/{_REAL}"
        with self.assertLogs("brain_core.recette", level="WARNING") as captured:
            code = publish([], environ=env, client=client, cwd=work)
        text = " ".join(captured.output)
        self.assertEqual(code, 1)
        self.assertEqual(client.calls, [])
        self.assertEqual(client.puts, [])
        self.assertIn("statut_depot", text)
        self.assertNotIn(OWNER, text)
        self.assertNotIn(_REAL, text)
        self.assertNotIn(SECRET, text)

    def test_the_verdict_sha_is_not_the_repository_head(self) -> None:
        client = _Client()
        client.heads = [SHA_B, SHA_B]
        client.live_issues = ((4, "closed", ()),)
        work = self._work()
        code = self._invoke(work, client, extra=(), launch=None)
        text = (work / "recette-verdict.json").read_text(encoding="utf-8")
        self.assertEqual(code, 0)
        self.assertEqual(self._payload(work)["sha"], SHA_A)
        self.assertNotIn(SHA_B, text)

    def test_a_missing_code_sha_is_a_gap(self) -> None:
        work = self._work()
        env = _env()
        del env[_SHA_ENV]
        code = main(
            ["--scenario", "scenario.json", "--cycles", "1"],
            environ=env,
            client=_Client(),
            cwd=work,
        )
        self.assertEqual(code, 1)
        self.assertEqual(self._payload(work)["sha"], "")
        self.assertIn("sha", self._payload(work)["ecarts"])

    def test_the_two_credentials_stay_apart(self) -> None:
        seen: list[str] = []

        def transport(request: object) -> dict[str, str]:
            headers = getattr(request, "headers", {})
            seen.append(str(headers.get("Authorization", "")))
            return {"sha": SHA_A}

        env = _env()
        env[_TOKEN_ENV] = _RECIPE
        env["GITHUB_TOKEN"] = _STATUS
        env["GITHUB_APP_ID"] = "12"
        env["GITHUB_APP_INSTALLATION_ID"] = "34"
        env["GITHUB_APP_PRIVATE_KEY_PATH"] = "absent"
        with patch("brain_core.recette.github_http_transport", transport):
            _open_client(env, None).head()
        self.assertEqual(seen, ["Bearer " + _RECIPE])
        self.assertNotIn(_STATUS, seen[0])
        self.assertNotIn("absent", seen[0])
        copied = _env()
        copied[_TOKEN_ENV] = _RECIPE
        copied["GITHUB_TOKEN"] = _RECIPE
        calls: list[Mapping[str, str]] = []

        def factory(received: Mapping[str, str]) -> object:
            calls.append(received)
            return _Client()

        with self.assertRaises(RecetteUnavailable):
            _open_client(copied, factory).head()
        self.assertEqual(calls, [])
        status_env = _env()
        status_env[_TOKEN_ENV] = _RECIPE
        status_env["GITHUB_TOKEN"] = _STATUS
        opened: list[Mapping[str, str]] = []

        def status_factory(received: Mapping[str, str]) -> object:
            opened.append(received)
            return _Marker()

        self.assertIsNotNone(_open_status(status_env, status_factory))
        self.assertEqual(len(opened), 1)
        self.assertNotIn(_TOKEN_ENV, opened[0])
        self.assertEqual(opened[0].get("GITHUB_TOKEN"), _STATUS)
        self.assertIsNone(_open_status(copied, status_factory))
        self.assertEqual(len(opened), 1)

    def test_github_posts_the_recette_context_on_the_exact_sha(self) -> None:
        hidden = "https://example.invalid/secret-chemin"
        transport = _StatusTransport(
            [
                [
                    {"context": CONTEXT, "state": "success", "target_url": hidden},
                    {"context": RECETTE_CONTEXT, "state": "failure"},
                ],
                {"state": "error", "context": RECETTE_CONTEXT, "description": "indetermine"},
                {"status": 403, "message": SECRET},
            ]
        )
        forge = GitHubForge(owner=OWNER, repo=REPO, transport=transport, token=SECRET)
        self.assertEqual(forge.recette_status(SHA_A), "failure")
        self.assertNotIn(hidden, transport.calls[0][1])
        self.assertEqual(forge.put_recette(SHA_A, "error"), "ok")
        posted = transport.calls[1]
        self.assertEqual(posted[0], "POST")
        self.assertEqual(posted[1], f"/repos/{OWNER}/{REPO}/statuses/{SHA_A}")
        self.assertEqual(
            posted[2],
            {"state": "error", "context": RECETTE_CONTEXT, "description": "indetermine"},
        )
        self.assertEqual(forge.put_recette(SHA_A, "success"), "permission")
        self.assertNotIn(SECRET, json.dumps(posted[2]))
        self.assertNotIn(hidden, json.dumps(posted[2]))
        alone = _StatusTransport([[{"context": CONTEXT, "state": "success", "target_url": hidden}]])
        other = GitHubForge(owner=OWNER, repo=REPO, transport=alone, token=SECRET)
        self.assertEqual(other.recette_status(SHA_A), "absent")
        self.assertEqual(other.put_recette(SHA_B, "pending"), "unavailable")
        self.assertEqual(len(alone.calls), 1)

    def test_the_view_does_not_post_until_publication(self) -> None:
        store = _Store()
        view = _GitHubView(store)
        work = self._work()
        code = self._invoke(work, view, extra=(), launch=None)
        self.assertEqual(code, 0)
        self.assertEqual(store.status_puts, [])
        posted = publish([], environ=_env(), client=view, cwd=work)
        self.assertEqual(posted, 0)
        self.assertEqual(store.status_puts, [(SHA_A, "success")])
        again = publish([], environ=_env(), client=view, cwd=work)
        self.assertEqual(again, 0)
        self.assertEqual(store.status_puts, [(SHA_A, "success")])

    def test_the_installed_entries_read_argv_and_environ(self) -> None:
        work = self._work()
        env = _env()
        env[_TOKEN_ENV] = _RECIPE
        recorded: dict[str, str] = {}

        def opened(source: Mapping[str, str], factory: object) -> object:
            del factory
            recorded["repo"] = str(source.get(_RECETTE, ""))
            return _Client()

        previous = Path.cwd()
        os.chdir(work)
        self.addCleanup(os.chdir, previous)
        with patch.dict(os.environ, env, clear=True):
            with patch("sys.argv", ["autre", "--scenario", "scenario.json", "--cycles", "1"]):
                with patch("brain_core.recette._open_client", opened):
                    with self.assertRaises(SystemExit) as caught:
                        console()
        self.assertNotEqual(self._payload(work)["ecarts"], ["scenario"])
        self.assertNotIn("verrou", self._payload(work)["ecarts"])
        self.assertEqual(recorded.get("repo"), f"{OWNER}/{REPO}")
        self.assertEqual(caught.exception.code, 0)
        _file(work, _canonical())
        prod = dict(env)
        prod["BRAIN_PROJECT_ENV"] = "prod"
        with patch.dict(os.environ, prod, clear=True):
            with patch("sys.argv", ["recette-publier"]):
                with patch("brain_core.recette._open_status", return_value=_Marker()) as status:
                    with self.assertRaises(SystemExit) as published:
                        publier()
        self.assertEqual(published.exception.code, 1)
        status.assert_not_called()

    def test_the_command_name_is_recette(self) -> None:
        source = (ROOT / "src" / "brain_core" / "recette.py").read_text(encoding="utf-8")
        project = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
        self.assertNotIn("harnais", source)
        self.assertIn('recette = "brain_core.recette:console"', project)
        self.assertIn('recette-publier = "brain_core.recette:publier"', project)

    def _work(self, payload: dict[str, object] | None = None) -> Path:
        folder = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, folder, True)
        body = _scenario() if payload is None else payload
        (folder / "scenario.json").write_text(json.dumps(body), encoding="utf-8")
        return folder

    def _invoke(
        self,
        work: Path,
        client: object,
        *,
        extra: tuple[str, ...],
        launch: _Launch | None,
    ) -> int:
        return main(
            ["--scenario", "scenario.json", "--cycles", "1", *extra],
            environ=_env(),
            client=client,
            executor=launch,
            cwd=work,
        )

    def _payload(self, work: Path) -> dict[str, object]:
        loaded = json.loads((work / "recette-verdict.json").read_text(encoding="utf-8"))
        self.assertIsInstance(loaded, dict)
        if not isinstance(loaded, dict):
            return {}
        return loaded

    @staticmethod
    def _factory(_env: dict[str, str]) -> object:
        raise AssertionError(SECRET)
