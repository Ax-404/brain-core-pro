"""Tests unitaires hors réseau pour les modèles et PostgresRepository."""

from __future__ import annotations

from datetime import datetime, timezone
import unittest
from typing import Any

from brain_core.persistence import (
    ClosureProofRecord,
    ExecutionRunRecord,
    InvalidPersistenceDataError,
    PostgresRepository,
    TrackedIssueRecord,
    TrackedPullRequestRecord,
    VerificationEvidenceInput,
)


_SAMPLE_SHA = "0123456789abcdef0123456789abcdef01234567"
_SAMPLE_TIME = datetime(2026, 11, 28, 12, 0, tzinfo=timezone.utc)


class _RecordingCursor:
    def __init__(self, conn: _RecordingConnection) -> None:
        self._conn = conn
        self._rows: list[tuple[Any, ...]] = []
        self.closed = False

    def execute(self, query: str, params: Any = None) -> None:
        self._conn.in_transaction = True
        self._conn.queries.append((query, params))
        if self._conn.fail_on_call is not None and len(self._conn.queries) == self._conn.fail_on_call:
            raise RuntimeError("Défaillance simulée en milieu de transaction.")
        if self._conn.queued_results:
            self._rows = self._conn.queued_results.pop(0)
        else:
            self._rows = []

    def fetchone(self) -> tuple[Any, ...] | None:
        return self._rows[0] if self._rows else None

    def fetchall(self) -> list[tuple[Any, ...]]:
        return list(self._rows)

    def close(self) -> None:
        self.closed = True


class _RecordingConnection:
    def __init__(
        self,
        queued_results: list[list[tuple[Any, ...]]] | None = None,
        *,
        fail_on_call: int | None = None,
    ) -> None:
        self.queued_results: list[list[tuple[Any, ...]]] = list(queued_results or [])
        self.queries: list[tuple[str, Any]] = []
        self.commits = 0
        self.rollbacks = 0
        self.in_transaction = False
        self.closed = False
        self.fail_on_call = fail_on_call

    def cursor(self) -> _RecordingCursor:
        return _RecordingCursor(self)

    def commit(self) -> None:
        self.in_transaction = False
        self.commits += 1

    def rollback(self) -> None:
        self.in_transaction = False
        self.rollbacks += 1

    def close(self) -> None:
        self.closed = True


class TestPersistenceModels(unittest.TestCase):
    def test_models_enforce_invariants(self) -> None:
        with self.assertRaises(InvalidPersistenceDataError):
            TrackedIssueRecord(
                id=1,
                forge="gitlab",
                repository="Ax-404/brain-core-pro",
                issue_number=1,
                title="Test",
                body="",
                author="Ax-404",
            )

        with self.assertRaises(InvalidPersistenceDataError):
            TrackedPullRequestRecord(
                id=1,
                forge="github",
                repository="Ax-404/brain-core-pro",
                pr_number=2,
                title="PR invalide",
                head_branch="main",
                base_branch="main",
            )

        with self.assertRaises(InvalidPersistenceDataError):
            TrackedPullRequestRecord(
                id=1,
                forge="github",
                repository="Ax-404/brain-core-pro",
                pr_number=2,
                title="SHA invalide",
                head_branch="reprise/persistance",
                base_branch="main",
                head_sha="not-a-sha",
            )

        with self.assertRaises(InvalidPersistenceDataError):
            ExecutionRunRecord(
                id=1,
                issue_id=1,
                adapter_name="null",
                branch="main",
                base_branch="main",
                status="noop",
                executed=False,
                summary="Invalide",
            )

        with self.assertRaises(InvalidPersistenceDataError):
            ClosureProofRecord(
                id=1,
                issue_id=1,
                summary="Preuve",
                valid=True,
                closes_automatically=True,  # type: ignore[arg-type]
            )


class TestPostgresRepositoryOffline(unittest.TestCase):
    def test_upsert_and_get_issue_use_parameterized_queries(self) -> None:
        issue_row = (
            10,
            "github",
            "Ax-404/brain-core-pro",
            42,
            42,
            "Persistance PostgreSQL",
            "Corps de test ; DROP TABLE tracked_issues; --",
            "Ax-404",
            "open",
            '["brain/mission-go"]',
            False,
            "https://forge.example.invalid/Ax-404/brain-core-pro/issues/42",
            _SAMPLE_TIME,
            _SAMPLE_TIME,
        )
        conn = _RecordingConnection(queued_results=[[issue_row], [issue_row], [issue_row]])
        repo = PostgresRepository(conn)

        created = repo.upsert_issue(
            forge="github",
            repository="Ax-404/brain-core-pro",
            issue_number=42,
            sync_issue_number=42,
            title="Persistance PostgreSQL",
            body="Corps de test ; DROP TABLE tracked_issues; --",
            author="Ax-404",
            labels=("brain/mission-go",),
            url="https://forge.example.invalid/Ax-404/brain-core-pro/issues/42",
        )
        self.assertEqual(created.id, 10)
        self.assertEqual(created.labels, ("brain/mission-go",))
        self.assertEqual(conn.commits, 1)

        upsert_sql, upsert_params = conn.queries[0]
        self.assertIn("%s", upsert_sql)
        self.assertNotIn("DROP TABLE", upsert_sql)
        self.assertIn("Corps de test ; DROP TABLE tracked_issues; --", upsert_params)

        fetched = repo.get_issue(
            forge="github",
            repository="Ax-404/brain-core-pro",
            issue_number=42,
        )
        self.assertEqual(fetched, created)
        self.assertFalse(conn.in_transaction)

        found = repo.find_issues_by_sync_number(
            repository="Ax-404/brain-core-pro",
            sync_issue_number=42,
            forge="github",
        )
        self.assertEqual(found, [created])
        self.assertFalse(conn.in_transaction)

    def test_upsert_pull_request_rejects_same_branch_before_touching_db(self) -> None:
        conn = _RecordingConnection()
        repo = PostgresRepository(conn)

        with self.assertRaises(InvalidPersistenceDataError):
            repo.upsert_pull_request(
                forge="github",
                repository="Ax-404/brain-core-pro",
                pr_number=7,
                title="PR interdite",
                head_branch="main",
                base_branch="main",
            )
        self.assertEqual(conn.queries, [])
        self.assertEqual(conn.commits, 0)

    def test_record_execution_run_commits_evidences_and_rolls_back_on_error(self) -> None:
        run_row = (
            100,
            10,
            20,
            "null",
            "reprise/persistance",
            "main",
            "noop",
            False,
            "Aucune exécution distante.",
            "https://runs.example.invalid/100",
            _SAMPLE_TIME,
        )
        ev_row = (
            200,
            100,
            "brain-pro-ci/verification",
            "passed",
            "Tests unitaires réussis.",
            "https://ci.example.invalid/checks/200",
            _SAMPLE_TIME,
        )
        conn = _RecordingConnection(queued_results=[[run_row], [ev_row]])
        repo = PostgresRepository(conn)

        record = repo.record_execution_run(
            issue_id=10,
            pull_request_id=20,
            adapter_name="null",
            branch="reprise/persistance",
            base_branch="main",
            status="noop",
            executed=False,
            summary="Aucune exécution distante.",
            reference_url="https://runs.example.invalid/100",
            verifications=(
                VerificationEvidenceInput(
                    check_name="brain-pro-ci/verification",
                    outcome="passed",
                    summary="Tests unitaires réussis.",
                    reference="https://ci.example.invalid/checks/200",
                ),
            ),
        )
        self.assertEqual(record.id, 100)
        self.assertEqual(len(record.verifications), 1)
        self.assertEqual(record.verifications[0].check_name, "brain-pro-ci/verification")
        self.assertEqual(conn.commits, 1)
        self.assertEqual(conn.rollbacks, 0)

        # Simulation d'erreur sur l'insertion de la vérification -> rollback complet.
        failing_conn = _RecordingConnection(
            queued_results=[[run_row]],
            fail_on_call=2,
        )
        failing_repo = PostgresRepository(failing_conn)
        with self.assertRaises(RuntimeError):
            failing_repo.record_execution_run(
                issue_id=10,
                adapter_name="null",
                branch="reprise/persistance",
                base_branch="main",
                status="noop",
                executed=False,
                summary="Exécution interrompue.",
                verifications=(
                    VerificationEvidenceInput(
                        check_name="brain-pro-ci/verification",
                        outcome="passed",
                        summary="OK",
                    ),
                ),
            )
        self.assertEqual(failing_conn.commits, 0)
        self.assertEqual(failing_conn.rollbacks, 1)

    def test_record_closure_proof_never_closes_automatically(self) -> None:
        proof_row = (
            300,
            10,
            20,
            "Vérification complète.",
            _SAMPLE_SHA,
            True,
            False,
            [],
            _SAMPLE_TIME,
        )
        conn = _RecordingConnection(queued_results=[[proof_row], [proof_row]])
        repo = PostgresRepository(conn)

        proof = repo.record_closure_proof(
            issue_id=10,
            pull_request_id=20,
            summary="Vérification complète.",
            valid=True,
            commit_sha=_SAMPLE_SHA,
        )
        self.assertTrue(proof.valid)
        self.assertFalse(proof.closes_automatically)
        self.assertEqual(conn.commits, 1)
        insert_sql, _params = conn.queries[0]
        self.assertIn("FALSE", insert_sql)
        self.assertNotIn("UPDATE tracked_issues", insert_sql)

        proofs = repo.list_closure_proofs(issue_id=10)
        self.assertEqual(proofs, [proof])
        self.assertFalse(conn.in_transaction)

    def test_list_issues_and_input_validation_reject_bad_arguments(self) -> None:
        conn = _RecordingConnection(queued_results=[[]])
        repo = PostgresRepository(conn)

        self.assertEqual(
            repo.list_issues(forge="github", repository="Ax-404/brain-core-pro", state="open"),
            [],
        )
        self.assertFalse(conn.in_transaction)
        query, params = conn.queries[0]
        self.assertIn("WHERE forge = %s AND repository = %s AND state = %s", query)
        self.assertEqual(params, ("github", "Ax-404/brain-core-pro", "open"))

        failing_read_conn = _RecordingConnection(fail_on_call=1)
        failing_read_repo = PostgresRepository(failing_read_conn)
        with self.assertRaises(RuntimeError):
            failing_read_repo.get_pull_request(
                forge="github",
                repository="Ax-404/brain-core-pro",
                pr_number=1,
            )
        self.assertFalse(failing_read_conn.in_transaction)
        self.assertEqual(failing_read_conn.rollbacks, 1)

        with self.assertRaises(InvalidPersistenceDataError):
            repo.upsert_issue(
                forge="github",
                repository="Ax-404/brain-core-pro",
                issue_number=1,
                title="Test",
                body="",
                author="Ax-404",
                labels="brain/mission-go",  # type: ignore[arg-type]
            )


class TestMissionLoopPersistence(unittest.TestCase):
    def test_open_loop_is_saved_and_reread_without_a_network(self) -> None:
        connection = _RecordingConnection([[]])
        repo = PostgresRepository(connection)
        repo.save_open_loop(
            {
                "repository": "example.invalid/org/projet",
                "issue_number": 2,
                "title": "Titre",
                "body": "Texte conservé comme donnée.",
                "author": "Ax-404",
                "labels": ("brain/mission-go",),
                "phase": "authorization",
                "verification_passed": False,
                "finished": False,
                "execution_status": None,
                "executed": False,
                "execution_summary": None,
                "verifications": (),
                "summary": "Autorisation de la mission.",
                "runtime_id": "passage-9",
            }
        )
        inserted = [query for query, _params in connection.queries if "INSERT INTO mission_loops" in query]
        self.assertEqual(len(inserted), 1)
        connection.queued_results.append(
            [
                (
                    "example.invalid/org/projet",
                    2,
                    "Titre",
                    "Texte conservé comme donnée.",
                    "Ax-404",
                    ["brain/mission-go"],
                    "authorization",
                    False,
                    None,
                    False,
                    None,
                    [],
                    "Autorisation de la mission.",
                    "passage-9",
                )
            ]
        )
        loaded = repo.load_open_loop()
        self.assertIsNotNone(loaded)
        assert loaded is not None  # nosec B101 # assertion de test
        self.assertEqual(loaded["phase"], "authorization")
        self.assertEqual(loaded["labels"], ("brain/mission-go",))
        self.assertEqual(loaded["verifications"], ())
        self.assertIs(loaded["verification_passed"], False)
        self.assertEqual(loaded["runtime_id"], "passage-9")
        self.assertIn("runtime_id", inserted[0])
        self.assertGreaterEqual(connection.commits, 1)

    def test_carried_verification_is_reread_without_a_network(self) -> None:
        connection = _RecordingConnection([[]])
        repo = PostgresRepository(connection)
        carried = (
            {
                "check_name": "controle",
                "outcome": "passed",
                "summary": "Contrôle déjà porté par le résultat.",
            },
        )
        repo.save_open_loop(
            {
                "repository": "example.invalid/org/projet",
                "issue_number": 2,
                "title": "Titre",
                "body": "Texte conservé comme donnée.",
                "author": "Ax-404",
                "labels": ("brain/mission-go",),
                "phase": "verification",
                "verification_passed": True,
                "finished": False,
                "execution_status": "succeeded",
                "executed": True,
                "execution_summary": "Exécution déjà faite.",
                "verifications": carried,
                "summary": "Vérification de l'exécution.",
            }
        )
        _query, params = connection.queries[-1]
        self.assertTrue(any(isinstance(item, str) and "controle" in item for item in params))
        connection.queued_results.append(
            [
                (
                    "example.invalid/org/projet",
                    2,
                    "Titre",
                    "Texte conservé comme donnée.",
                    "Ax-404",
                    ["brain/mission-go"],
                    "verification",
                    True,
                    "succeeded",
                    True,
                    "Exécution déjà faite.",
                    [
                        {
                            "check_name": "controle",
                            "outcome": "passed",
                            "summary": "Contrôle déjà porté par le résultat.",
                        }
                    ],
                    "Vérification de l'exécution.",
                    None,
                )
            ]
        )
        loaded = repo.load_open_loop()
        self.assertIsNotNone(loaded)
        assert loaded is not None  # nosec B101 # assertion de test
        self.assertEqual(loaded["verifications"], carried)


if __name__ == "__main__":
    unittest.main()
