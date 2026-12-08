"""Vérification réelle des cinq conditions avant apply."""

from __future__ import annotations

import unittest
from datetime import datetime, timezone

from brain_core.commande import console, promote_main, revert_main
from brain_core.controle import ControleErreur
from brain_core.cycle_journal import reset_last_summary, write_cycle
from brain_core.environnement import CODES, ENV_VAR
from brain_core.installe import installed_sha, resolve_reference_sha
from brain_core.lecture import read_once
from brain_core.persistence import load_migrations
from brain_core.persistence.project_store import PostgresProjectStore
from brain_core.promotion_gates import ORDER, first_missing, verify
from brain_core.forge.ports import ForgeIssue
from brain_core.contracts import STOP_LABEL


WHEN = datetime(2026, 12, 8, tzinfo=timezone.utc)
SHA = "a" * 40
OTHER = "b" * 40
REPO = "exemple/depot"
SECRET = "jeton-interdit"


class _Row:
    def __init__(self, conn: "_Conn") -> None:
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
        self.row: tuple[object, ...] | None = None
        self.writes = 0
        loaded = load_migrations()
        self.migrations: list[tuple[object, ...]] = (
            [(item.version, item.checksum) for item in loaded] if applied else []
        )

    def cursor(self) -> _Row:
        return _Row(self)

    def commit(self) -> None:
        return None

    def rollback(self) -> None:
        return None

    def close(self) -> None:
        return None


class OperationalError(Exception):
    __module__ = "psycopg"


class _CutConn(_Conn):
    def cursor(self) -> _Row:
        raise OperationalError("SSL connection has been closed unexpectedly")


class _Reads:
    def __init__(self) -> None:
        self.job_state = "success"
        self.verification_state = "success"
        self.recette_state = "success"
        self.error = ""

    def job(self, sha: str) -> str:
        return self._touch("job", self.job_state)

    def verification(self, sha: str) -> str:
        return self._touch("verification", self.verification_state)

    def recette(self, sha: str) -> str:
        return self._touch("recette", self.recette_state)

    def _touch(self, name: str, state: str) -> str:
        if self.error == "refus":
            raise ControleErreur("refus")
        if self.error == name:
            raise ControleErreur("illisible")
        return state


class _StopForge:
    def list_issues(self, *, state: str = "open", labels: object = None) -> list[ForgeIssue]:
        del labels
        return [
            ForgeIssue(
                number=1,
                title="stop",
                body="x",
                state=state,
                author="axel",
                labels=(STOP_LABEL,),
                updated_at=WHEN,
            )
        ]

    def get_issue(self, number: int) -> ForgeIssue:
        return self.list_issues()[0]


def _summary(*, halted: bool = False) -> dict[str, object]:
    reset_last_summary()
    if halted:
        cycle = read_once(_StopForge(), repository=REPO, clock=lambda: WHEN)
        write_cycle(repository=REPO, cycle=cycle, tick=None, notes=())
    else:
        payload = {
            "kind": "summary",
            "ts": "2026-12-08T00:00:00Z",
            "cycle": "abc",
            "repository": REPO,
            "seen": 0,
            "launched": 0,
            "refused": 0,
            "waiting": 0,
        }
        from brain_core import cycle_journal as journal

        journal._remember_summary(payload)
    from brain_core.cycle_journal import last_summary

    found = last_summary()
    assert found is not None  # nosec B101 # assertion de test
    return dict(found)


class TestInstalledSha(unittest.TestCase):
    def test_resolve_requires_installed_and_matching_request(self) -> None:
        self.assertEqual(resolve_reference_sha(requested=None, installed=SHA), SHA)
        self.assertEqual(resolve_reference_sha(requested=SHA, installed=SHA), SHA)
        self.assertEqual(resolve_reference_sha(requested=OTHER, installed=SHA), "")
        self.assertEqual(resolve_reference_sha(requested=SHA, installed=""), "")
        self.assertEqual(installed_sha(override=SHA), SHA)
        self.assertEqual(installed_sha(override="court"), "")


class TestPromotionGates(unittest.TestCase):
    def tearDown(self) -> None:
        reset_last_summary()

    def test_all_green_promotes_and_rerun_is_unchanged(self) -> None:
        conn = _Conn()
        lecture = _Reads()
        summary = _summary()
        with self.assertLogs("brain_core.cycle_journal", level="INFO"):
            promote_main(
                "exemple",
                "depot",
                environ={ENV_VAR: "prod"},
                connection=conn,
                clock=lambda: WHEN,
                installed=SHA,
                lecture=lecture,
                summary=summary,
            )
        self.assertEqual(conn.writes, 1)
        line = PostgresProjectStore(conn).load(REPO)
        assert line is not None  # nosec B101 # assertion de test
        self.assertEqual(line.environment, "prod")
        with self.assertLogs("brain_core.cycle_journal", level="INFO") as second:
            promote_main(
                "exemple",
                "depot",
                environ={ENV_VAR: "prod"},
                connection=conn,
                clock=lambda: WHEN,
                installed=SHA,
                lecture=lecture,
                summary=summary,
            )
        self.assertEqual(conn.writes, 1)
        text = "\n".join(second.output)
        self.assertIn('"reason":"unchanged"', text)

    def test_each_missing_condition_refuses_without_write(self) -> None:
        cases = (
            ("job_state", "failure", "ci_green"),
            ("verification_state", "absent", "verification_ok"),
            ("recette_state", "pending", "recette_ok"),
        )
        for attr, state, expected in cases:
            with self.subTest(expected=expected):
                conn = _Conn()
                lecture = _Reads()
                setattr(lecture, attr, state)
                with self.assertLogs("brain_core.commande", level="WARNING") as captured:
                    with self.assertRaises(SystemExit) as caught:
                        promote_main(
                            "exemple",
                            "depot",
                            environ={ENV_VAR: "prod"},
                            connection=conn,
                            clock=lambda: WHEN,
                            installed=SHA,
                            lecture=lecture,
                            summary=_summary(),
                        )
                self.assertEqual(caught.exception.code, 2)
                self.assertEqual(conn.writes, 0)
                self.assertIn(expected, "\n".join(captured.output))
                self.assertNotIn(SECRET, "\n".join(captured.output))

        conn = _Conn()
        with self.assertLogs("brain_core.commande", level="WARNING") as captured:
            with self.assertRaises(SystemExit) as caught:
                promote_main(
                    "exemple",
                    "depot",
                    environ={ENV_VAR: "prod"},
                    connection=conn,
                    clock=lambda: WHEN,
                    installed=SHA,
                    lecture=_Reads(),
                    summary=None,
                )
        self.assertEqual(caught.exception.code, 2)
        self.assertEqual(conn.writes, 0)
        self.assertIn("cycle_summary", "\n".join(captured.output))

        halted = _summary(halted=True)
        self.assertIn("halt_cause", halted)
        conn = _Conn()
        with self.assertLogs("brain_core.commande", level="WARNING") as captured:
            with self.assertRaises(SystemExit) as caught:
                promote_main(
                    "exemple",
                    "depot",
                    environ={ENV_VAR: "prod"},
                    connection=conn,
                    clock=lambda: WHEN,
                    installed=SHA,
                    lecture=_Reads(),
                    summary=halted,
                )
        self.assertEqual(caught.exception.code, 2)
        self.assertEqual(conn.writes, 0)
        self.assertIn("cycle_summary", "\n".join(captured.output))

        conn = _Conn(applied=False)
        with self.assertLogs("brain_core.commande", level="WARNING") as captured:
            with self.assertRaises(SystemExit) as caught:
                promote_main(
                    "exemple",
                    "depot",
                    environ={ENV_VAR: "prod"},
                    connection=conn,
                    clock=lambda: WHEN,
                    installed=SHA,
                    lecture=_Reads(),
                    summary=_summary(),
                )
        self.assertEqual(caught.exception.code, 2)
        self.assertEqual(conn.writes, 0)
        self.assertIn("migrations_listed", "\n".join(captured.output))

    def test_sha_mismatch_and_dry_run_write_nothing(self) -> None:
        conn = _Conn()
        with self.assertLogs("brain_core.commande", level="WARNING") as captured:
            with self.assertRaises(SystemExit) as caught:
                promote_main(
                    "exemple",
                    "depot",
                    environ={ENV_VAR: "prod"},
                    connection=conn,
                    clock=lambda: WHEN,
                    installed=SHA,
                    sha=OTHER,
                    lecture=_Reads(),
                    summary=_summary(),
                )
        self.assertEqual(caught.exception.code, 2)
        self.assertEqual(conn.writes, 0)
        self.assertIn("sha", "\n".join(captured.output))

        with self.assertLogs("brain_core.commande", level="INFO") as captured:
            promote_main(
                "exemple",
                "depot",
                environ={ENV_VAR: "prod"},
                connection=conn,
                clock=lambda: WHEN,
                installed=SHA,
                lecture=_Reads(),
                summary=_summary(),
                dry_run=True,
            )
        self.assertEqual(conn.writes, 0)
        text = "\n".join(captured.output)
        self.assertIn("dry_run=1", text)
        for name in ORDER:
            self.assertIn(f"{name}=1", text)

    def test_console_dry_run_and_permission_refus(self) -> None:
        conn = _Conn()
        lecture = _Reads()
        lecture.error = "refus"
        with self.assertLogs("brain_core.commande", level="WARNING") as captured:
            with self.assertRaises(SystemExit) as caught:
                promote_main(
                    "exemple",
                    "depot",
                    environ={ENV_VAR: "prod"},
                    connection=conn,
                    clock=lambda: WHEN,
                    installed=SHA,
                    lecture=lecture,
                    summary=_summary(),
                )
        self.assertEqual(caught.exception.code, 2)
        self.assertEqual(conn.writes, 0)
        self.assertIn("statuses", "\n".join(captured.output))
        self.assertIn("checks", "\n".join(captured.output))

        from unittest.mock import patch

        with patch("brain_core.commande.installed_sha", return_value=SHA):
            with patch("brain_core.commande.verify") as mocked:
                mocked.return_value = (
                    CODES,
                    {name: True for name in ORDER},
                    "",
                )
                with self.assertLogs("brain_core.commande", level="INFO") as captured:
                    console(
                        ["promouvoir", "--dry-run", "--sha", SHA, "exemple", "depot"],
                        environ={ENV_VAR: "prod"},
                        connection=conn,
                        clock=lambda: WHEN,
                    )
        self.assertEqual(conn.writes, 0)
        self.assertIn("dry_run=1", "\n".join(captured.output))

    def test_connection_cut_on_promote_and_revert(self) -> None:
        with self.assertLogs("brain_core.commande", level="WARNING") as captured:
            with self.assertRaises(SystemExit) as caught:
                promote_main(
                    "exemple",
                    "depot",
                    environ={ENV_VAR: "prod"},
                    connection=_CutConn(),
                    clock=lambda: WHEN,
                    codes=CODES,
                )
        self.assertEqual(caught.exception.code, 2)
        self.assertIsNone(caught.exception.__cause__)
        self.assertIn("Connexion à la base impossible.", "\n".join(captured.output))
        self.assertNotIn("example.invalid", "\n".join(captured.output))

        with self.assertLogs("brain_core.commande", level="WARNING") as captured:
            with self.assertRaises(SystemExit) as caught:
                promote_main(
                    "exemple",
                    "depot",
                    environ={ENV_VAR: "prod"},
                    connection=_CutConn(),
                    clock=lambda: WHEN,
                    installed=SHA,
                    lecture=_Reads(),
                    summary=_summary(),
                )
        self.assertEqual(caught.exception.code, 2)
        self.assertIsNone(caught.exception.__cause__)
        self.assertIn("Connexion à la base impossible.", "\n".join(captured.output))

        with self.assertLogs("brain_core.commande", level="WARNING") as captured:
            with self.assertRaises(SystemExit) as caught:
                revert_main(
                    "exemple",
                    "depot",
                    environ={ENV_VAR: "prod"},
                    connection=_CutConn(),
                    clock=lambda: WHEN,
                )
        self.assertEqual(caught.exception.code, 2)
        self.assertIsNone(caught.exception.__cause__)
        self.assertIn("Connexion à la base impossible.", "\n".join(captured.output))

    def test_verify_helpers(self) -> None:
        found, states, gate = verify(
            SHA,
            connection=_Conn(),
            environ={},
            lecture=_Reads(),
            summary=_summary(),
        )
        self.assertEqual(gate, "")
        self.assertEqual(found, CODES)
        self.assertEqual(first_missing(states), "")
        self.assertEqual(first_missing({"ci_green": False}), "ci_green")


if __name__ == "__main__":
    unittest.main()
