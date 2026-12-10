"""Plafond de corrections : redémarrage, idempotence, concurrence, remise à zéro."""

from __future__ import annotations

import json
import tempfile
import threading
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from brain_core.contracts import DEFAULT_AUTHORIZED_AUTHOR, MISSION_GO_LABEL
from brain_core.corrections import (
    CEILING,
    REASON,
    CorrectionRequest,
    CorrectionSignal,
    JournalAlert,
    MemoryCorrectionLedger,
)
from brain_core.forge.ports import ForgeError, ForgeIssue
from brain_core.garde import (
    DEFAULT_DAILY_CAP,
    DEFAULT_MIN_INTERVAL_SECONDS,
    SERVICE_ACTOR,
    GuardDecision,
    config_from_env,
)
from brain_core.orchestrateur import Orchestrateur, TickOutcome
from brain_core.persistence.correction_store import PostgresCorrectionStore
from brain_core.recette import _LEDGER, main


ROOT = Path(__file__).resolve().parents[1]
REPO = "exemple/depot"
WHEN = datetime(2026, 12, 7, 12, tzinfo=timezone.utc)
TITLE = "titre-secret"
BODY = "corps-secret"
SHA = "a" * 40


class _Capture:
    def __init__(self) -> None:
        self.calls = 0
        self.avis: list[object] = []

    def emit(self, avis: object | None = None, **champs: object) -> None:
        self.calls += 1
        if avis is not None:
            self.avis.append(avis)
        elif champs:
            self.avis.append(champs)


class _RecetteLedger:
    def __init__(self) -> None:
        self.requests: list[CorrectionRequest] = []

    def note(self, request: CorrectionRequest) -> None:
        self.requests.append(request)


class _RecetteClient:
    def head(self) -> str:
        return SHA

    def decisions(self) -> tuple[str, ...]:
        return ("accepte",)

    def statuses(self, sha: str) -> tuple[str, ...]:
        del sha
        return ("success",)

    def journal(self) -> tuple[str, ...]:
        return ("cycle",)

    def issue(self, number: int) -> str:
        del number
        return "ok"

    def restore(self, issues: object, pulls: object) -> str:
        del issues, pulls
        return "ok"


class _RecetteExecutor:
    def __init__(self) -> None:
        self.calls = 0

    def launch(self) -> None:
        self.calls += 1


class _Rows:
    def __init__(self, db: _DB) -> None:
        self._db = db
        self._one: tuple[object, ...] | None = None

    def execute(self, query: str, params: object = None) -> None:
        self._one = self._db.apply(query, params)

    def fetchone(self) -> tuple[object, ...] | None:
        return self._one

    def fetchall(self) -> list[tuple[object, ...]]:
        return [] if self._one is None else [self._one]

    def close(self) -> None:
        return None


class _DB:
    def __init__(self) -> None:
        self.counters: dict[tuple[object, ...], tuple[object, ...]] = {}
        self.attempts: dict[tuple[object, ...], tuple[object, ...]] = {}

    def cursor(self) -> _Rows:
        return _Rows(self)

    def commit(self) -> None:
        return None

    def rollback(self) -> None:
        return None

    def close(self) -> None:
        return None

    def apply(self, query: str, params: object) -> tuple[object, ...] | None:
        if "pg_advisory_xact_lock" in query:
            return None
        if not isinstance(params, tuple):
            raise AssertionError("paramètres")
        if "SELECT blocked FROM correction_counter" in query:
            row = self.counters.get((params[0], "issue", params[1]))
            return None if row is None else (row[2],)
        if "FROM correction_counter" in query:
            return self.counters.get((params[0], params[1], params[2]))
        if "FROM correction_attempt" in query:
            return self.attempts.get((params[0], params[1], params[2], params[3]))
        if "INSERT INTO correction_counter" in query:
            self.counters[(params[0], params[1], params[2])] = (params[3], params[4], params[5])
            return None
        if "INSERT INTO correction_attempt" in query:
            self.attempts[(params[0], params[1], params[2], params[3])] = (params[4], params[5], params[6])
            return None
        raise AssertionError(query)


def _req(
    source: str,
    attempt: str,
    now: datetime,
    signals: tuple[CorrectionSignal, ...] = (),
    *,
    kind: str = "issue",
    number: int = 4,
) -> CorrectionRequest:
    return CorrectionRequest(kind, number, source, attempt, now, signals)


class TestCeiling(unittest.TestCase):
    def test_limits_stay_and_the_repository_variable_is_absent(self) -> None:
        self.assertEqual(CEILING, 2)
        self.assertEqual(DEFAULT_MIN_INTERVAL_SECONDS, 21600)
        self.assertEqual(DEFAULT_DAILY_CAP, 3)
        blank = config_from_env({})
        self.assertEqual((blank.min_interval_seconds, blank.daily_cap), (21600, 3))
        source = (ROOT / "src" / "brain_core" / "corrections.py").read_text(encoding="utf-8")
        self.assertNotIn("BRAIN_RECETTE_REPOSITORY", source)
        up = (ROOT / "src/brain_core/persistence/sql/0010_correction_ceiling.up.sql").read_text(encoding="utf-8")
        down = (ROOT / "src/brain_core/persistence/sql/0010_correction_ceiling.down.sql").read_text(encoding="utf-8")
        self.assertIn("Retour arrière", up)
        self.assertNotIn("INSERT", up.upper())
        self.assertNotIn("DELETE", up.upper())
        self.assertIn("DROP TABLE IF EXISTS correction_attempt", down)
        self.assertIn("DROP TABLE IF EXISTS correction_counter", down)
        self.assertIn("retour arrière", down)

    def test_two_attempts_then_the_ceiling_is_idempotent(self) -> None:
        alert = _Capture()
        ledger = MemoryCorrectionLedger(REPO, alert=alert)
        first = ledger.note(_req("tests", "a", WHEN))
        second = ledger.note(_req("recette", "b", WHEN + timedelta(seconds=1)))
        self.assertEqual((first.attempts, first.relaunch), (1, True))
        self.assertEqual((second.attempts, second.relaunch, second.reason), (2, True, "recette"))
        replay = ledger.note(_req("recette", "b", WHEN + timedelta(seconds=1)))
        self.assertEqual(replay.outcome, "replay")
        self.assertEqual(replay.attempts, 2)
        stopped = ledger.note(_req("tests", "c", WHEN + timedelta(seconds=2)))
        self.assertEqual(stopped.outcome, "stopped")
        self.assertEqual((stopped.reason, stopped.relaunch, stopped.attempts), (REASON, False, 2))
        self.assertEqual(alert.calls, 1)
        again = ledger.note(_req("tests", "c", WHEN + timedelta(seconds=2)))
        self.assertEqual(again.outcome, "replay")
        self.assertEqual(alert.calls, 1)
        pull = ledger.note(_req("tests", "p", WHEN, kind="pull", number=4))
        self.assertEqual(pull.attempts, 1)
        self.assertTrue(pull.relaunch)

    def test_restart_keeps_the_counter(self) -> None:
        alert = _Capture()
        first = MemoryCorrectionLedger(REPO, alert=alert)
        first.note(_req("tests", "a", WHEN))
        first.note(_req("tests", "b", WHEN))
        states, seen = first.snapshot()
        restarted = MemoryCorrectionLedger(REPO, states, seen, alert)
        decision = restarted.note(_req("tests", "c", WHEN + timedelta(seconds=3)))
        self.assertEqual(decision.reason, REASON)
        self.assertEqual(decision.attempts, 2)
        self.assertEqual(alert.calls, 1)

    def test_two_threads_admit_only_one_past_the_last_slot(self) -> None:
        alert = _Capture()
        ledger = MemoryCorrectionLedger(REPO, alert=alert)
        ledger.note(_req("tests", "seed", WHEN))
        barrier = threading.Barrier(2)
        found: list[str] = []
        gate = threading.Lock()

        def worker(attempt: str) -> None:
            barrier.wait()
            decision = ledger.note(_req("tests", attempt, WHEN + timedelta(seconds=1)))
            with gate:
                found.append(decision.outcome)

        threads = [threading.Thread(target=worker, args=(name,)) for name in ("fil-1", "fil-2")]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        self.assertEqual(sorted(found), ["counted", "stopped"])
        self.assertEqual(alert.calls, 1)

    def test_commit_and_service_comment_do_not_reset(self) -> None:
        ledger = MemoryCorrectionLedger(REPO, alert=_Capture())
        ledger.note(_req("tests", "a", WHEN))
        ledger.note(_req("recette", "b", WHEN + timedelta(seconds=1)))
        commit = ledger.note(
            _req(
                "tests",
                "commit",
                WHEN + timedelta(seconds=2),
                (CorrectionSignal("commit", "cursor-agent", WHEN + timedelta(seconds=2)),),
            )
        )
        self.assertEqual(commit.attempts, 2)
        self.assertFalse(commit.relaunch)
        human_commit = ledger.note(
            _req(
                "tests",
                "commit-humain",
                WHEN + timedelta(seconds=3),
                (CorrectionSignal("commit", DEFAULT_AUTHORIZED_AUTHOR, WHEN + timedelta(seconds=3)),),
            )
        )
        self.assertEqual(human_commit.attempts, 2)
        bot = ledger.note(
            _req(
                "tests",
                "bot",
                WHEN + timedelta(seconds=4),
                (CorrectionSignal("comment", SERVICE_ACTOR, WHEN + timedelta(seconds=4)),),
            )
        )
        self.assertEqual(bot.attempts, 2)
        self.assertEqual(bot.reason, REASON)
        agent = ledger.note(
            _req(
                "recette",
                "agent",
                WHEN + timedelta(seconds=5),
                (CorrectionSignal("comment", "cursor-agent", WHEN + timedelta(seconds=5)),),
            )
        )
        self.assertEqual(agent.attempts, 2)

    def test_a_later_human_comment_resets_the_counter(self) -> None:
        ledger = MemoryCorrectionLedger(REPO, alert=_Capture())
        ledger.note(_req("tests", "a", WHEN))
        ledger.note(_req("tests", "b", WHEN + timedelta(seconds=1)))
        ledger.note(_req("tests", "c", WHEN + timedelta(seconds=2)))
        moment = WHEN + timedelta(seconds=3)
        opened = ledger.note(
            _req("tests", "humain", moment, (CorrectionSignal("comment", DEFAULT_AUTHORIZED_AUTHOR, moment),))
        )
        self.assertEqual((opened.outcome, opened.attempts, opened.relaunch), ("counted", 1, True))
        change = WHEN + timedelta(seconds=4)
        ledger.note(_req("tests", "d", change))
        reset = ledger.note(
            _req(
                "recette",
                "changement",
                change + timedelta(seconds=1),
                (CorrectionSignal("change", DEFAULT_AUTHORIZED_AUTHOR, change + timedelta(seconds=1)),),
            )
        )
        self.assertEqual(reset.attempts, 1)

    def test_alert_line_has_no_title_and_no_body(self) -> None:
        ledger = MemoryCorrectionLedger(REPO)
        ledger.note(_req("tests", TITLE, WHEN))
        ledger.note(_req("tests", BODY, WHEN))
        with self.assertLogs("brain_core.corrections", level="WARNING") as captured:
            ledger.note(_req("tests", "c", WHEN))
        text = "\n".join(captured.output)
        self.assertIn("event=alerte reason=plafond_corrections", text)
        self.assertNotIn(TITLE, text)
        self.assertNotIn(BODY, text)
        self.assertIsInstance(JournalAlert(), JournalAlert)

    def test_postgres_restart_and_idempotence(self) -> None:
        db = _DB()
        alert = _Capture()
        store = PostgresCorrectionStore(db, REPO, alert)
        store.note(_req("tests", "a", WHEN))
        store.note(_req("tests", "a", WHEN))
        self.assertEqual(len(db.attempts), 1)
        restarted = PostgresCorrectionStore(db, REPO, alert)
        second = restarted.note(_req("recette", "b", WHEN))
        self.assertEqual(second.attempts, 2)
        stopped = restarted.note(_req("tests", "c", WHEN))
        self.assertEqual(stopped.reason, REASON)
        fresh = PostgresCorrectionStore(db, REPO, alert)
        self.assertEqual(fresh.refusal(4), GuardDecision("refused", REASON, 4))
        self.assertIsNone(fresh.refusal(9))
        self.assertEqual(alert.calls, 1)

    def test_blocked_issue_is_not_relaunched(self) -> None:
        issue = ForgeIssue(
            4,
            "Titre",
            (
                "### OBJECTIF\ndonnée\n### FINI QUAND\ntermine\n### JAMAIS\nrien\n"
                "### CRITÈRES D'ACCEPTATION\nun critère\n"
                "### FICHIERS CONCERNÉS\npaquet/exemple.py\n"
                "### HORS PÉRIMÈTRE\nhors de ce lot\n"
                "### TESTS ATTENDUS\npytest du lot"
            ),
            DEFAULT_AUTHORIZED_AUTHOR,
            labels=(MISSION_GO_LABEL,),
        )

        class _Forge:
            def list_issues(self, *, state: str = "open", labels: object = None) -> list[ForgeIssue]:
                del labels
                return [issue] if issue.state == state else []

            def get_issue(self, number: int) -> ForgeIssue:
                if number != issue.number:
                    raise ForgeError("absente")
                return issue

        class _Adapter:
            def __init__(self) -> None:
                self.calls = 0

            def execute(self, request: object) -> object:
                self.calls += 1
                raise AssertionError(request)

        adapter = _Adapter()

        def clock() -> datetime:
            return WHEN

        opened = Orchestrateur(repository=REPO, forge=_Forge(), adapter=adapter, clock=clock)
        held = opened.tick()
        self.assertIs(held.outcome, TickOutcome.HELD)
        orchestrateur = Orchestrateur(repository=REPO, forge=_Forge(), adapter=adapter, clock=clock)
        orchestrateur.use_correction_gate(lambda number: GuardDecision("refused", REASON, number))
        result = orchestrateur.tick()
        self.assertIs(result.outcome, TickOutcome.INACTIVE)
        self.assertIsNone(result.execution)
        self.assertEqual(adapter.calls, 0)
        self.assertIs(result.deploys, False)

    def test_recette_failure_counts_without_launching(self) -> None:
        ledger = _RecetteLedger()
        executor = _RecetteExecutor()
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "scenario.json").write_text(
                json.dumps(
                    {
                        "nom": "passage",
                        "cas": [
                            {"id": "refus", "attendu": "refus"},
                            {"id": "plafonds", "attendu": "plafond"},
                            {"id": "issue-illisible", "attendu": "illisible"},
                        ],
                        "depart": {
                            "issues": [{"number": 4, "state": "open", "labels": []}],
                            "pulls": [{"number": 8, "state": "open", "head": SHA}],
                        },
                    }
                ),
                encoding="utf-8",
            )
            token = _LEDGER.set(ledger)
            try:
                code = main(
                    ["--scenario", "scenario.json", "--cycles", "1"],
                    environ={
                        "BRAIN_GITHUB_OWNER": "alpha",
                        "BRAIN_GITHUB_REPOSITORY": "delta",
                        "BRAIN_PROJECT_ENV": "staging",
                        "BRAIN_ALLOWED_REPOSITORIES": "alpha/beta",
                        "BRAIN_RECETTE_REPOSITORY": "alpha/beta",
                        "BRAIN_RECETTE_SHA": SHA,
                    },
                    client=_RecetteClient(),
                    executor=executor,
                    cwd=root,
                )
            finally:
                _LEDGER.reset(token)
        self.assertEqual(code, 1)
        self.assertEqual(executor.calls, 0)
        self.assertEqual(
            [(item.kind, item.number, item.source) for item in ledger.requests],
            [("issue", 4, "recette"), ("pull", 8, "recette")],
        )
