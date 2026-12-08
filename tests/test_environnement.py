"""Environnement courant : staging ou prod, hors réseau."""

from __future__ import annotations

import inspect
import json
import unittest
from datetime import datetime, timezone

from brain_core.commande import console, main, promote_main, revert_main, run
from brain_core.contracts import STOP_LABEL
from brain_core.environnement import (
    CODES,
    ENV_VAR,
    ProjectEnvError,
    ProjectLine,
    apply,
    decide,
    environment_from_env,
)
from brain_core.forge.ports import ForgeIssue
from brain_core.lecture import InvalidLectureError
from brain_core.persistence.project_store import PostgresProjectStore


WHEN = datetime(2026, 12, 6, tzinfo=timezone.utc)
LATER = datetime(2026, 12, 7, tzinfo=timezone.utc)
REPO = "exemple/depot"
HOSTILE = "https://example.invalid/secret"
MISSING = CODES - {"migrations_listed"}


class _Row:
    def __init__(self, conn: _Conn) -> None:
        self._conn = conn
        self._found: tuple[object, ...] | None = None
        self._many: list[tuple[object, ...]] = []

    def execute(self, query: str, params: object = None) -> None:
        if "schema_migrations" in query and query.strip().upper().startswith("SELECT"):
            self._many = list(self._conn.migrations)
            self._found = None
            return
        if query.startswith("SELECT"):
            self._found = self._conn.row
            self._many = []
            return
        if query.startswith("INSERT") and isinstance(params, tuple):
            self._conn.row = (params[1], params[2], params[3])
            self._conn.writes += 1
            self._found = None
            self._many = []

    def fetchone(self) -> tuple[object, ...] | None:
        return self._found

    def fetchall(self) -> list[tuple[object, ...]]:
        return list(self._many)

    def close(self) -> None:
        return None


class _Conn:
    def __init__(self, *, applied: bool = True) -> None:
        from brain_core.persistence import load_migrations

        self.row: tuple[object, ...] | None = None
        self.writes = 0
        loaded = load_migrations()
        self.migrations = [(m.version, m.checksum) for m in loaded] if applied else []

    def cursor(self) -> _Row:
        return _Row(self)

    def commit(self) -> None:
        return None

    def rollback(self) -> None:
        return None

    def close(self) -> None:
        return None


class _Silent:
    def cursor(self) -> object:
        raise AssertionError("cursor")

    def commit(self) -> None:
        raise AssertionError("commit")

    def rollback(self) -> None:
        return None

    def close(self) -> None:
        return None


class _Forge:
    def list_issues(self, **kwargs: object) -> list[object]:
        raise AssertionError("list")


class _Stop:
    def list_issues(self, *, state: str = "open", labels: object = None) -> list[ForgeIssue]:
        del labels
        issue = _stopped()
        return [issue] if issue.state == state else []

    def get_issue(self, number: int) -> ForgeIssue:
        del number
        return _stopped()


def _stopped() -> ForgeIssue:
    return ForgeIssue(1, "Arret", "arret", "lecteur", labels=(STOP_LABEL,))


def _boot(
    conn: _Conn,
    environ: dict[str, str],
    codes: frozenset[str] | tuple[str, ...] = (),
    when: datetime = WHEN,
) -> None:
    run(
        _Stop(),
        repository=REPO,
        environ=environ,
        connection=conn,
        clock=lambda: when,
        sleep=lambda _duration: None,
        promotion_codes=codes,
    )


class _Spy:
    def load(self, repository: str) -> ProjectLine | None:
        raise AssertionError(repository)

    def save(self, line: ProjectLine) -> None:
        raise AssertionError(line.environment)


def _rows(output: list[str]) -> list[dict[str, object]]:
    return [json.loads(line[line.index("{") :]) for line in output]


class TestEnvironmentDecision(unittest.TestCase):
    def test_absent_or_empty_means_staging_and_other_values_are_unknown(self) -> None:
        self.assertEqual(environment_from_env({}), "staging")
        self.assertEqual(environment_from_env({ENV_VAR: "  "}), "staging")
        self.assertEqual(environment_from_env({ENV_VAR: "prod"}), "prod")
        with self.assertRaises(ProjectEnvError) as caught:
            environment_from_env({ENV_VAR: HOSTILE})
        self.assertNotIn("example.invalid", str(caught.exception))

    def test_forbidden_incomplete_and_same_environment(self) -> None:
        forbidden = decide(HOSTILE, "prod", CODES)
        incomplete = decide("staging", "prod", MISSING)
        same = decide("prod", "prod", CODES)
        self.assertEqual((forbidden.decision, forbidden.reason, forbidden.persist), ("refused", "forbidden", False))
        self.assertEqual(forbidden.environment, "")
        self.assertIs(forbidden.deploys, False)
        self.assertEqual(
            (incomplete.decision, incomplete.reason, incomplete.environment, incomplete.persist),
            ("refused", "promotion_incomplete", "staging", False),
        )
        self.assertEqual((same.decision, same.reason, same.persist), ("unchanged", "unchanged", False))

    def test_recipe_stays_required_without_bypass(self) -> None:
        self.assertIn("recette_ok", CODES)
        self.assertEqual(tuple(inspect.signature(decide).parameters), ("current", "requested", "codes"))
        self.assertEqual(
            tuple(inspect.signature(apply).parameters),
            ("store", "repository", "requested", "codes", "now"),
        )
        absent = CODES - {"recette_ok"}
        refused = decide("staging", "prod", absent)
        self.assertEqual(
            (refused.decision, refused.reason, refused.persist, refused.deploys),
            ("refused", "promotion_incomplete", False, False),
        )
        disguised = decide("staging", "prod", absent | {"dispense", "success"})
        self.assertEqual(
            (disguised.decision, disguised.reason, disguised.persist),
            ("refused", "promotion_incomplete", False),
        )
        with self.assertRaises(TypeError):
            decide("staging", "prod", absent, **{"dispense": True})
        accepted = decide("staging", "prod", CODES)
        self.assertEqual((accepted.decision, accepted.reason, accepted.persist), ("accepted", "promotion", True))
        self.assertIs(accepted.deploys, False)


class TestEnvironmentStore(unittest.TestCase):
    def test_promotion_idempotence_rollback_and_restart(self) -> None:
        conn = _Conn()
        store = PostgresProjectStore(conn)
        with self.assertLogs("brain_core.cycle_journal", level="INFO") as captured:
            refused = apply(store, REPO, "prod", MISSING, WHEN)
            accepted = apply(store, REPO, "prod", CODES, WHEN)
            again = apply(store, REPO, "prod", CODES, LATER)
        self.assertEqual(refused.reason, "promotion_incomplete")
        self.assertEqual((accepted.decision, accepted.reason, accepted.deploys), ("accepted", "promotion", False))
        self.assertEqual((again.decision, again.reason), ("unchanged", "unchanged"))
        self.assertEqual(conn.writes, 1)
        fresh = PostgresProjectStore(conn)
        line = fresh.load(REPO)
        assert line is not None  # nosec B101 # assertion de test
        self.assertEqual((line.environment, line.reason, line.recorded_at), ("prod", "promotion", WHEN))
        rolled = apply(fresh, REPO, "staging", (), LATER)
        self.assertEqual((rolled.decision, rolled.reason, rolled.environment), ("accepted", "rollback", "staging"))
        reread = PostgresProjectStore(conn).load(REPO)
        assert reread is not None  # nosec B101 # assertion de test
        self.assertEqual((reread.environment, reread.reason, reread.recorded_at), ("staging", "rollback", LATER))
        self.assertEqual(conn.writes, 2)
        text = "\n".join(captured.output)
        self.assertNotIn(HOSTILE, text)
        self.assertEqual(
            [(row["decision"], row["reason"]) for row in _rows(captured.output)],
            [("refused", "promotion_incomplete"), ("accepted", "promotion"), ("unchanged", "unchanged")],
        )

    def test_unknown_request_does_not_touch_the_store(self) -> None:
        with self.assertLogs("brain_core.cycle_journal", level="INFO") as captured:
            decision = apply(_Spy(), REPO, HOSTILE, CODES, WHEN)
        self.assertEqual(decision.decision, "refused")
        self.assertEqual(decision.reason, "unknown")
        self.assertIs(decision.persist, False)
        self.assertIs(decision.deploys, False)
        text = "\n".join(captured.output)
        self.assertNotIn("example.invalid", text)
        self.assertNotIn("https://", text)
        self.assertEqual(_rows(captured.output)[0]["reason"], "unknown")

    def test_a_stored_foreign_value_is_forbidden_and_not_echoed(self) -> None:
        conn = _Conn()
        conn.row = (HOSTILE, WHEN, "promotion")
        decision = apply(PostgresProjectStore(conn), REPO, "prod", CODES, LATER)
        self.assertEqual((decision.decision, decision.reason, decision.persist), ("refused", "forbidden", False))
        self.assertEqual(conn.writes, 0)
        self.assertEqual(conn.row[0], HOSTILE)


class TestEnvironmentStartup(unittest.TestCase):
    def test_run_refuses_before_any_write(self) -> None:
        with self.assertLogs("brain_core.cycle_journal", level="INFO") as captured:
            with self.assertRaises(InvalidLectureError):
                run(
                    _Forge(),
                    repository=REPO,
                    environ={ENV_VAR: HOSTILE},
                    connection=_Silent(),
                    sleep=lambda _duration: None,
                )
        text = "\n".join(captured.output)
        self.assertNotIn("example.invalid", text)
        self.assertEqual(_rows(captured.output)[0]["reason"], "unknown")

    def test_main_exits_before_the_connection(self) -> None:
        with self.assertLogs("brain_core.cycle_journal", level="INFO") as captured:
            with self.assertRaises(SystemExit) as caught:
                main(object(), repository=REPO, environ={ENV_VAR: "hors-liste"}, connection=_Silent())
        self.assertEqual(caught.exception.code, 2)
        self.assertNotIn("hors-liste", "\n".join(captured.output))

    def test_startup_writes_once_and_restart_does_not_duplicate(self) -> None:
        conn = _Conn()
        with self.assertLogs("brain_core.cycle_journal", level="INFO") as first:
            _boot(conn, {ENV_VAR: "prod"}, CODES, WHEN)
        self.assertEqual(conn.writes, 1)
        line = PostgresProjectStore(conn).load(REPO)
        assert line is not None  # nosec B101 # assertion de test
        self.assertEqual((line.environment, line.reason, line.recorded_at), ("prod", "promotion", WHEN))
        opened = _rows(first.output)[0]
        self.assertEqual(
            (opened["kind"], opened["decision"], opened["reason"], opened["environment"]),
            ("environment", "accepted", "promotion", "prod"),
        )
        with self.assertLogs("brain_core.cycle_journal", level="INFO") as second:
            _boot(conn, {ENV_VAR: "prod"}, CODES, LATER)
        self.assertEqual(conn.writes, 1)
        kept = PostgresProjectStore(conn).load(REPO)
        assert kept is not None  # nosec B101 # assertion de test
        self.assertEqual(kept.recorded_at, WHEN)
        again = next(row for row in _rows(second.output) if row.get("kind") == "environment")
        self.assertEqual((again["decision"], again["reason"], again["environment"]), ("unchanged", "unchanged", "prod"))

    def test_startup_forbidden_transition_is_explicit(self) -> None:
        conn = _Conn()
        conn.row = (HOSTILE, WHEN, "promotion")
        with self.assertLogs("brain_core.cycle_journal", level="INFO") as captured:
            with self.assertRaises(InvalidLectureError) as caught:
                _boot(conn, {ENV_VAR: "prod"}, CODES, LATER)
        self.assertIn("forbidden", str(caught.exception))
        self.assertNotIn(HOSTILE, str(caught.exception))
        self.assertNotIn("example.invalid", str(caught.exception))
        self.assertEqual(conn.writes, 0)
        text = "\n".join(captured.output)
        self.assertNotIn(HOSTILE, text)
        self.assertNotIn("example.invalid", text)
        self.assertEqual(_rows(captured.output)[0]["reason"], "forbidden")

    def test_startup_incomplete_promotion_is_explicit(self) -> None:
        conn = _Conn()
        with self.assertRaises(InvalidLectureError) as caught:
            _boot(conn, {ENV_VAR: "prod"}, MISSING, WHEN)
        self.assertIn("promotion_incomplete", str(caught.exception))
        self.assertIn("brain-lecture promouvoir", str(caught.exception))
        self.assertEqual(conn.writes, 0)
        self.assertIsNone(PostgresProjectStore(conn).load(REPO))

    def test_absent_or_blank_variable_journals_staging_without_a_line(self) -> None:
        for environ in ({}, {ENV_VAR: "   "}):
            with self.subTest(environ=tuple(environ.items())):
                conn = _Conn()
                with self.assertLogs("brain_core.cycle_journal", level="INFO") as captured:
                    _boot(conn, environ, (), WHEN)
                self.assertEqual(conn.writes, 0)
                row = _rows(captured.output)[0]
                self.assertEqual(
                    (row["kind"], row["decision"], row["reason"], row["environment"]),
                    ("environment", "unchanged", "unchanged", "staging"),
                )

    def test_invalid_variable_at_startup_does_not_write(self) -> None:
        conn = _Conn()
        with self.assertLogs("brain_core.cycle_journal", level="INFO") as captured:
            with self.assertRaises(InvalidLectureError):
                _boot(conn, {ENV_VAR: HOSTILE}, CODES, WHEN)
        self.assertEqual(conn.writes, 0)
        text = "\n".join(captured.output)
        self.assertNotIn(HOSTILE, text)
        self.assertNotIn("example.invalid", text)
        self.assertEqual(_rows(captured.output)[0]["reason"], "unknown")

    def test_main_exits_on_a_refused_transition_without_echoing_it(self) -> None:
        conn = _Conn()
        conn.row = (HOSTILE, WHEN, "promotion")
        with self.assertLogs("brain_core.cycle_journal", level="INFO") as captured:
            with self.assertRaises(SystemExit) as caught:
                main(
                    _Stop(),
                    repository=REPO,
                    environ={ENV_VAR: "prod"},
                    connection=conn,
                    clock=lambda: LATER,
                    sleep=lambda _duration: None,
                    promotion_codes=CODES,
                )
        self.assertEqual(caught.exception.code, 2)
        text = "\n".join(captured.output)
        self.assertNotIn(HOSTILE, text)
        self.assertNotIn("example.invalid", text)
        self.assertEqual(_rows(captured.output)[0]["reason"], "forbidden")

    def test_main_exits_on_incomplete_promotion_with_the_command(self) -> None:
        conn = _Conn()
        with self.assertLogs("brain_core.commande", level="WARNING") as captured:
            with self.assertLogs("brain_core.cycle_journal", level="INFO") as journal:
                with self.assertRaises(SystemExit) as caught:
                    main(
                        _Stop(),
                        repository=REPO,
                        environ={ENV_VAR: "prod"},
                        connection=conn,
                        clock=lambda: WHEN,
                        sleep=lambda _duration: None,
                    )
        self.assertEqual(caught.exception.code, 2)
        self.assertEqual(conn.writes, 0)
        self.assertIsNone(PostgresProjectStore(conn).load(REPO))
        text = "\n".join(captured.output)
        self.assertIn("Lancez : brain-lecture promouvoir", text)
        self.assertEqual(_rows(journal.output)[0]["reason"], "promotion_incomplete")


class TestPromotionCommand(unittest.TestCase):
    def test_promotion_writes_prod_and_rerun_is_unchanged(self) -> None:
        conn = _Conn()
        environ = {ENV_VAR: "prod"}
        with self.assertLogs("brain_core.cycle_journal", level="INFO") as first:
            promote_main("exemple", "depot", environ=environ, connection=conn, clock=lambda: WHEN, codes=CODES)
        self.assertEqual(conn.writes, 1)
        line = PostgresProjectStore(conn).load(REPO)
        assert line is not None  # nosec B101 # assertion de test
        self.assertEqual((line.environment, line.reason, line.recorded_at), ("prod", "promotion", WHEN))
        opened = _rows(first.output)[0]
        self.assertEqual(
            (opened["kind"], opened["decision"], opened["reason"], opened["environment"]),
            ("environment", "accepted", "promotion", "prod"),
        )
        with self.assertLogs("brain_core.cycle_journal", level="INFO") as second:
            promote_main("exemple", "depot", environ=environ, connection=conn, clock=lambda: LATER, codes=CODES)
        self.assertEqual(conn.writes, 1)
        kept = PostgresProjectStore(conn).load(REPO)
        assert kept is not None  # nosec B101 # assertion de test
        self.assertEqual(kept.recorded_at, WHEN)
        again = next(row for row in _rows(second.output) if row.get("kind") == "environment")
        self.assertEqual((again["decision"], again["reason"], again["environment"]), ("unchanged", "unchanged", "prod"))

    def test_missing_code_refuses_without_a_line(self) -> None:
        conn = _Conn()
        with self.assertLogs("brain_core.cycle_journal", level="INFO") as captured:
            with self.assertRaises(SystemExit) as caught:
                promote_main(
                    "exemple",
                    "depot",
                    environ={ENV_VAR: "prod"},
                    connection=conn,
                    clock=lambda: WHEN,
                    codes=MISSING,
                )
        self.assertEqual(caught.exception.code, 2)
        self.assertEqual(conn.writes, 0)
        self.assertIsNone(PostgresProjectStore(conn).load(REPO))
        self.assertEqual(_rows(captured.output)[0]["reason"], "promotion_incomplete")
        self.assertNotIn("jeton-interdit", "\n".join(captured.output))

    def test_startup_after_promotion_does_not_refuse(self) -> None:
        conn = _Conn()
        environ = {ENV_VAR: "prod"}
        promote_main("exemple", "depot", environ=environ, connection=conn, clock=lambda: WHEN, codes=CODES)
        with self.assertLogs("brain_core.cycle_journal", level="INFO") as captured:
            _boot(conn, environ, (), LATER)
        self.assertEqual(conn.writes, 1)
        kept = PostgresProjectStore(conn).load(REPO)
        assert kept is not None  # nosec B101 # assertion de test
        self.assertEqual((kept.environment, kept.reason, kept.recorded_at), ("prod", "promotion", WHEN))
        again = next(row for row in _rows(captured.output) if row.get("kind") == "environment")
        self.assertEqual((again["decision"], again["reason"]), ("unchanged", "unchanged"))

    def test_startup_names_the_promotion_command_without_a_secret(self) -> None:
        conn = _Conn()
        hidden = {ENV_VAR: "prod", "BRAIN_CORE_DATABASE_URL": "jeton-interdit"}
        with self.assertLogs("brain_core.commande", level="WARNING") as captured:
            with self.assertRaises(InvalidLectureError) as caught:
                _boot(conn, hidden, (), WHEN)
        self.assertIn("brain-lecture promouvoir", str(caught.exception))
        text = "\n".join(captured.output)
        self.assertIn("brain-lecture promouvoir", text)
        self.assertNotIn("jeton-interdit", text)
        self.assertNotIn("example.invalid", text)
        self.assertEqual(conn.writes, 0)

    def test_console_promotes_with_the_five_codes(self) -> None:
        conn = _Conn()
        environ = {ENV_VAR: "prod", "BRAIN_CORE_DATABASE_URL": "jeton-interdit"}
        with self.assertLogs("brain_core.cycle_journal", level="INFO") as captured:
            promote_main("exemple", "depot", environ=environ, connection=conn, clock=lambda: WHEN, codes=CODES)
        self.assertEqual(conn.writes, 1)
        line = PostgresProjectStore(conn).load(REPO)
        assert line is not None  # nosec B101 # assertion de test
        self.assertEqual((line.environment, line.reason), ("prod", "promotion"))
        self.assertNotIn("jeton-interdit", "\n".join(captured.output))

    def test_console_reverts_to_staging(self) -> None:
        conn = _Conn()
        environ = {ENV_VAR: "prod", "BRAIN_CORE_DATABASE_URL": "jeton-interdit"}
        promote_main("exemple", "depot", environ=environ, connection=conn, clock=lambda: WHEN, codes=CODES)
        with self.assertLogs("brain_core.cycle_journal", level="INFO") as captured:
            console(["revenir", "exemple", "depot"], environ=environ, connection=conn, clock=lambda: LATER)
        self.assertEqual(conn.writes, 2)
        line = PostgresProjectStore(conn).load(REPO)
        assert line is not None  # nosec B101 # assertion de test
        self.assertEqual((line.environment, line.reason, line.recorded_at), ("staging", "rollback", LATER))
        text = "\n".join(captured.output)
        self.assertNotIn("jeton-interdit", text)
        row = next(item for item in _rows(captured.output) if item.get("kind") == "environment")
        self.assertEqual((row["decision"], row["reason"], row["environment"]), ("accepted", "rollback", "staging"))

    def test_promotion_refuses_when_the_variable_is_not_prod(self) -> None:
        conn = _Conn()
        with self.assertLogs("brain_core.commande", level="WARNING") as captured:
            with self.assertRaises(SystemExit) as caught:
                promote_main(
                    "exemple",
                    "depot",
                    environ={ENV_VAR: HOSTILE},
                    connection=conn,
                    clock=lambda: WHEN,
                )
        self.assertEqual(caught.exception.code, 2)
        self.assertEqual(conn.writes, 0)
        text = "\n".join(captured.output)
        self.assertNotIn(HOSTILE, text)
        self.assertNotIn("example.invalid", text)

    def test_revert_rolls_back_through_the_transition(self) -> None:
        conn = _Conn()
        environ = {ENV_VAR: "prod"}
        promote_main("exemple", "depot", environ=environ, connection=conn, clock=lambda: WHEN, codes=CODES)
        with self.assertLogs("brain_core.cycle_journal", level="INFO") as captured:
            revert_main("exemple", "depot", environ=environ, connection=conn, clock=lambda: LATER)
        self.assertEqual(conn.writes, 2)
        line = PostgresProjectStore(conn).load(REPO)
        assert line is not None  # nosec B101 # assertion de test
        self.assertEqual((line.environment, line.reason, line.recorded_at), ("staging", "rollback", LATER))
        row = next(item for item in _rows(captured.output) if item.get("kind") == "environment")
        self.assertEqual((row["decision"], row["reason"], row["environment"]), ("accepted", "rollback", "staging"))


SHA = "a" * 40
OTHER = "b" * 40


class OperationalError(Exception):
    __module__ = "psycopg"


class _Cut(_Conn):
    def cursor(self) -> _Row:
        raise OperationalError("SSL connection has been closed unexpectedly")


class _Reads:
    def __init__(self) -> None:
        self.job_state = self.verification_state = self.recette_state = "success"
        self.error = ""

    def job(self, sha: str) -> str:
        return self._one("job", self.job_state)

    def verification(self, sha: str) -> str:
        return self._one("verification", self.verification_state)

    def recette(self, sha: str) -> str:
        return self._one("recette", self.recette_state)

    def _one(self, name: str, state: str) -> str:
        from brain_core.controle import ControleErreur

        if self.error == "refus":
            raise ControleErreur("refus")
        if self.error == name:
            raise ControleErreur("illisible")
        return state


def _summary() -> dict[str, object]:
    from brain_core import cycle_journal as journal
    from brain_core.cycle_journal import last_summary, reset_last_summary

    reset_last_summary()
    journal._remember_summary(
        {
            "kind": "summary", "ts": "2026-12-08T00:00:00Z", "cycle": "abc",
            "repository": REPO, "seen": 0, "launched": 0, "refused": 0, "waiting": 0,
        }
    )
    found = last_summary()
    assert found is not None  # nosec B101 # assertion de test
    return dict(found)


def _go(conn: _Conn, **extra: object) -> None:
    promote_main(
        "exemple", "depot", environ={ENV_VAR: "prod"}, connection=conn, clock=lambda: WHEN, **extra
    )  # type: ignore[arg-type]


class TestPromotionGates(unittest.TestCase):
    def tearDown(self) -> None:
        from brain_core.cycle_journal import reset_last_summary

        reset_last_summary()

    def test_verify_then_promote_dry_run_and_gaps(self) -> None:
        from brain_core.installe import resolve_reference_sha
        from brain_core.promotion_gates import ORDER, first_missing, verify

        self.assertEqual(resolve_reference_sha(requested=SHA, installed=SHA), SHA)
        self.assertEqual(resolve_reference_sha(requested=OTHER, installed=SHA), "")
        conn, lecture, summary = _Conn(), _Reads(), _summary()
        with self.assertLogs("brain_core.cycle_journal", level="INFO"):
            _go(conn, installed=SHA, lecture=lecture, summary=summary)
        self.assertEqual(conn.writes, 1)
        with self.assertLogs("brain_core.cycle_journal", level="INFO") as second:
            _go(conn, installed=SHA, lecture=lecture, summary=summary)
        self.assertEqual(conn.writes, 1)
        self.assertIn('"reason":"unchanged"', "\n".join(second.output))
        with self.assertLogs("brain_core.commande", level="INFO") as dry:
            _go(conn, installed=SHA, lecture=_Reads(), summary=_summary(), dry_run=True)
        self.assertIn("dry_run=1", "\n".join(dry.output))
        for name in ORDER:
            self.assertIn(f"{name}=1", "\n".join(dry.output))
        for attr, state, expected in (
            ("job_state", "failure", "ci_green"),
            ("verification_state", "absent", "verification_ok"),
            ("recette_state", "pending", "recette_ok"),
        ):
            with self.subTest(expected=expected):
                bad = _Reads()
                setattr(bad, attr, state)
                gap = _Conn()
                with self.assertLogs("brain_core.commande", level="WARNING") as captured:
                    with self.assertRaises(SystemExit) as caught:
                        _go(gap, installed=SHA, lecture=bad, summary=_summary())
                self.assertEqual((caught.exception.code, gap.writes), (2, 0))
                self.assertIn(expected, "\n".join(captured.output))
        for summary in (None, {"kind": "summary", "halt_cause": "stop_issue"}):
            gap = _Conn()
            with self.assertLogs("brain_core.commande", level="WARNING") as captured:
                with self.assertRaises(SystemExit) as caught:
                    _go(gap, installed=SHA, lecture=_Reads(), summary=summary)
            self.assertEqual((caught.exception.code, gap.writes), (2, 0))
            self.assertIn("cycle_summary", "\n".join(captured.output))
        gap = _Conn(applied=False)
        with self.assertLogs("brain_core.commande", level="WARNING") as captured:
            with self.assertRaises(SystemExit) as caught:
                _go(gap, installed=SHA, lecture=_Reads(), summary=_summary())
        self.assertEqual((caught.exception.code, gap.writes), (2, 0))
        self.assertIn("migrations_listed", "\n".join(captured.output))
        with self.assertLogs("brain_core.commande", level="WARNING") as captured:
            with self.assertRaises(SystemExit) as caught:
                _go(_Conn(), installed=SHA, sha=OTHER, lecture=_Reads(), summary=_summary())
        self.assertEqual(caught.exception.code, 2)
        self.assertIn("sha", "\n".join(captured.output))
        lecture = _Reads()
        lecture.error = "refus"
        with self.assertLogs("brain_core.commande", level="WARNING") as captured:
            with self.assertRaises(SystemExit) as caught:
                _go(_Conn(), installed=SHA, lecture=lecture, summary=_summary())
        self.assertEqual(caught.exception.code, 2)
        self.assertIn("statuses", "\n".join(captured.output))
        found, states, gate = verify(
            SHA, connection=_Conn(), environ={}, lecture=_Reads(), summary=_summary()
        )
        self.assertEqual((gate, found, first_missing(states)), ("", CODES, ""))

    def test_connection_cut_on_promote_and_revert(self) -> None:
        for call in (
            lambda: _go(_Cut(), codes=CODES),
            lambda: _go(_Cut(), installed=SHA, lecture=_Reads(), summary=_summary()),
            lambda: revert_main(
                "exemple", "depot", environ={ENV_VAR: "prod"}, connection=_Cut(), clock=lambda: WHEN
            ),
        ):
            with self.subTest():
                with self.assertLogs("brain_core.commande", level="WARNING") as captured:
                    with self.assertRaises(SystemExit) as caught:
                        call()
                self.assertEqual(caught.exception.code, 2)
                self.assertIsNone(caught.exception.__cause__)
                self.assertIn("Connexion à la base impossible.", "\n".join(captured.output))

    def test_console_dry_run_parses_flags(self) -> None:
        from unittest.mock import patch

        from brain_core.promotion_gates import ORDER

        conn = _Conn()
        with patch("brain_core.commande.installed_sha", return_value=SHA):
            with patch(
                "brain_core.commande.verify",
                return_value=(CODES, {name: True for name in ORDER}, ""),
            ):
                with self.assertLogs("brain_core.commande", level="INFO") as captured:
                    console(
                        ["promouvoir", "--dry-run", "--sha", SHA, "exemple", "depot"],
                        environ={ENV_VAR: "prod"},
                        connection=conn,
                        clock=lambda: WHEN,
                    )
        self.assertEqual(conn.writes, 0)
        self.assertIn("dry_run=1", "\n".join(captured.output))
