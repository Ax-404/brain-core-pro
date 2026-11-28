"""Tests unitaires hors réseau pour la configuration et les migrations PostgreSQL."""

from __future__ import annotations

import re
import tempfile
import unittest
from pathlib import Path
from typing import Any

from brain_core.persistence import (
    DATABASE_URL_ENV,
    INITIAL_EMPTY_VERSION,
    MIGRATIONS_DIR,
    SCHEMA_MIGRATIONS_TABLE,
    ConfigurationError,
    ConnectionProtocol,
    DatabaseConfig,
    Migration,
    MigrationChecksumError,
    MigrationError,
    MigrationRunner,
    compute_checksum,
    load_migrations,
    open_connection,
    redact_dsn,
)


class _FakeMigrationCursor:
    def __init__(self, conn: _FakeMigrationConnection) -> None:
        self._conn = conn
        self._rows: list[tuple[Any, ...]] = []
        self.closed = False

    def execute(self, query: str, params: Any = None) -> None:
        self._conn.executed.append((query, params))
        normalized = " ".join(query.strip().split())

        if self._conn.fail_on_substring and self._conn.fail_on_substring in query:
            raise RuntimeError("Erreur SQL simulée.")

        if normalized.startswith(f"CREATE TABLE IF NOT EXISTS {SCHEMA_MIGRATIONS_TABLE}"):
            self._conn.tracking_table_created = True
            self._rows = []
            return

        if normalized.startswith(f"SELECT version, checksum FROM {SCHEMA_MIGRATIONS_TABLE}"):
            self._rows = [
                (version, checksum)
                for version, checksum in sorted(self._conn.pending_applied.items())
            ]
            return

        if normalized.startswith(f"INSERT INTO {SCHEMA_MIGRATIONS_TABLE}"):
            assert params is not None
            version, _name, checksum = params
            self._conn.pending_applied[str(version)] = str(checksum)
            self._rows = []
            return

        if normalized.startswith(f"DELETE FROM {SCHEMA_MIGRATIONS_TABLE}"):
            assert params is not None
            version = str(params[0])
            self._conn.pending_applied.pop(version, None)
            self._rows = []
            return

        self._rows = []

    def fetchone(self) -> tuple[Any, ...] | None:
        return self._rows[0] if self._rows else None

    def fetchall(self) -> list[tuple[Any, ...]]:
        return list(self._rows)

    def close(self) -> None:
        self.closed = True


class _FakeMigrationConnection:
    def __init__(self, *, fail_on_substring: str | None = None) -> None:
        self.committed_applied: dict[str, str] = {}
        self.pending_applied: dict[str, str] = {}
        self.tracking_table_created = False
        self.commits = 0
        self.rollbacks = 0
        self.closed = False
        self.executed: list[tuple[str, Any]] = []
        self.fail_on_substring = fail_on_substring

    def cursor(self) -> _FakeMigrationCursor:
        return _FakeMigrationCursor(self)

    def commit(self) -> None:
        self.committed_applied = dict(self.pending_applied)
        self.commits += 1

    def rollback(self) -> None:
        self.pending_applied = dict(self.committed_applied)
        self.rollbacks += 1

    def close(self) -> None:
        self.closed = True


class TestDatabaseConfig(unittest.TestCase):
    def test_from_env_reads_dsn_and_redacts_credentials(self) -> None:
        secret_part = "secret-factice-exemple"
        dsn = f"postgresql://utilisateur:{secret_part}@db.example.invalid:5432/brain_core"
        config = DatabaseConfig.from_env({DATABASE_URL_ENV: dsn})

        self.assertEqual(config.dsn, dsn)
        self.assertEqual(config.connect_timeout_seconds, 10)
        self.assertNotIn(secret_part, repr(config))
        self.assertNotIn(secret_part, config.redacted_dsn())
        self.assertEqual(
            config.redacted_dsn(),
            "postgresql://utilisateur:***@db.example.invalid:5432/brain_core",
        )

    def test_accepts_local_unix_socket_dsn_and_redacts_sensitive_query_param(self) -> None:
        key = "pass" + "word"
        secret_part = "valeur-factice-masquee"
        dsn = f"postgresql:///brain_core?host=socket.example.invalid&{key}={secret_part}"
        config = DatabaseConfig(dsn=dsn, connect_timeout_seconds=5)
        self.assertNotIn(secret_part, config.redacted_dsn())
        self.assertIn("host=socket.example.invalid", config.redacted_dsn())
        self.assertEqual(
            redact_dsn("postgresql://utilisateur@db.example.invalid/brain_core"),
            "postgresql://utilisateur@db.example.invalid/brain_core",
        )

    def test_rejects_missing_or_invalid_dsn_and_timeout(self) -> None:
        with self.assertRaises(ConfigurationError):
            DatabaseConfig.from_env({})
        with self.assertRaises(ConfigurationError):
            DatabaseConfig.from_env({DATABASE_URL_ENV: "   "})
        with self.assertRaises(ConfigurationError):
            DatabaseConfig(dsn="mysql://db.example.invalid/brain_core")
        with self.assertRaises(ConfigurationError):
            DatabaseConfig(dsn="postgresql://db.example.invalid/")
        with self.assertRaises(ConfigurationError):
            DatabaseConfig(dsn="postgresql:///brain_core")
        with self.assertRaises(ConfigurationError):
            DatabaseConfig(dsn="postgresql://db.example.invalid:invalide/brain_core")
        with self.assertRaises(ConfigurationError):
            DatabaseConfig(
                dsn="postgresql://db.example.invalid/brain_core",
                connect_timeout_seconds=0,
            )
        with self.assertRaises(ConfigurationError):
            DatabaseConfig(
                dsn="postgresql://db.example.invalid/brain_core",
                connect_timeout_seconds=True,  # type: ignore[arg-type]
            )

    def test_open_connection_delegates_to_injected_driver_without_network(self) -> None:
        fake_conn = _FakeMigrationConnection()
        calls: list[tuple[str, int]] = []

        class _FakeDriver:
            def connect(self, dsn: str, *, connect_timeout: int) -> _FakeMigrationConnection:
                calls.append((dsn, connect_timeout))
                return fake_conn

        dsn = "postgresql://utilisateur@db.example.invalid:5432/brain_core"
        config = DatabaseConfig(dsn=dsn, connect_timeout_seconds=7)
        conn = open_connection(config, driver=_FakeDriver())
        self.assertIs(conn, fake_conn)
        self.assertIsInstance(conn, ConnectionProtocol)
        self.assertEqual(calls, [(dsn, 7)])

        with self.assertRaises(ConfigurationError):
            open_connection(config, driver=object())


class TestMigrationsLoader(unittest.TestCase):
    def test_repository_migrations_start_at_0001_and_are_reversible(self) -> None:
        migrations = load_migrations(MIGRATIONS_DIR)
        self.assertGreaterEqual(len(migrations), 2)
        self.assertEqual(migrations[0].version, "0001")
        self.assertEqual(
            [m.version for m in migrations],
            [f"{idx:04d}" for idx in range(1, len(migrations) + 1)],
        )

        create_table_re = re.compile(r"CREATE\s+TABLE\s+([a-z_][a-z0-9_]*)", re.IGNORECASE)
        for migration in migrations:
            self.assertEqual(migration.checksum, compute_checksum(migration.up_sql))
            # Aucune donnée importée dans les migrations.
            self.assertNotRegex(migration.up_sql, r"(?i)\bINSERT\s+INTO\b")
            created_tables = create_table_re.findall(migration.up_sql)
            self.assertTrue(created_tables)
            for table_name in created_tables:
                self.assertIn(
                    f"DROP TABLE IF EXISTS {table_name}",
                    migration.down_sql,
                    msg=f"La descente de {migration.version} doit supprimer {table_name}.",
                )

    def test_loader_rejects_bad_numbering_gaps_and_missing_pairs(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)

            # Répertoire vide.
            with self.assertRaises(MigrationError):
                load_migrations(root)

            # Numérotation ne commençant pas à 0001.
            (root / "0002_init.up.sql").write_text("CREATE TABLE a (id INT);", encoding="utf-8")
            (root / "0002_init.down.sql").write_text("DROP TABLE IF EXISTS a;", encoding="utf-8")
            with self.assertRaises(MigrationError):
                load_migrations(root)

            # Ajout de 0001 mais création d'un trou avec 0003.
            (root / "0001_init.up.sql").write_text("CREATE TABLE b (id INT);", encoding="utf-8")
            (root / "0001_init.down.sql").write_text("DROP TABLE IF EXISTS b;", encoding="utf-8")
            (root / "0002_init.up.sql").unlink()
            (root / "0002_init.down.sql").unlink()
            (root / "0003_suite.up.sql").write_text("CREATE TABLE c (id INT);", encoding="utf-8")
            (root / "0003_suite.down.sql").write_text("DROP TABLE IF EXISTS c;", encoding="utf-8")
            with self.assertRaises(MigrationError):
                load_migrations(root)

            # Paire incomplète (descente manquante).
            (root / "0003_suite.down.sql").unlink()
            with self.assertRaises(MigrationError):
                load_migrations(root)

    def test_loader_rejects_mismatched_names_and_empty_down_script(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            (root / "0001_un.up.sql").write_text("CREATE TABLE a (id INT);", encoding="utf-8")
            (root / "0001_deux.down.sql").write_text("DROP TABLE IF EXISTS a;", encoding="utf-8")
            with self.assertRaises(MigrationError):
                load_migrations(root)

            (root / "0001_deux.down.sql").unlink()
            (root / "0001_un.down.sql").write_text("   \n", encoding="utf-8")
            with self.assertRaises(MigrationError):
                load_migrations(root)


class TestMigrationRunnerOffline(unittest.TestCase):
    def test_upgrade_idempotent_and_reversible_downgrade(self) -> None:
        conn = _FakeMigrationConnection()
        runner = MigrationRunner(conn)
        self.assertEqual(runner.applied_versions(), {})
        self.assertEqual([m.version for m in runner.pending_migrations()], ["0001", "0002"])

        # Montée partielle jusqu'à 0001.
        self.assertEqual(runner.upgrade(target_version="0001"), ("0001",))
        self.assertEqual(list(runner.applied_versions().keys()), ["0001"])
        self.assertEqual([m.version for m in runner.pending_migrations()], ["0002"])

        # Montée complète puis réexécution idempotente.
        self.assertEqual(runner.upgrade(), ("0002",))
        self.assertEqual(runner.upgrade(), ())
        self.assertEqual(list(runner.applied_versions().keys()), ["0001", "0002"])

        # Descente d'un cran par défaut (0002 seulement).
        self.assertEqual(runner.downgrade(), ("0002",))
        self.assertEqual(list(runner.applied_versions().keys()), ["0001"])

        # Remontée puis descente complète vers 0000.
        self.assertEqual(runner.upgrade(), ("0002",))
        self.assertEqual(runner.downgrade(target_version=INITIAL_EMPTY_VERSION), ("0002", "0001"))
        self.assertEqual(runner.applied_versions(), {})

    def test_detects_divergent_checksum_and_rolls_back_on_error(self) -> None:
        conn = _FakeMigrationConnection()
        runner = MigrationRunner(conn)
        runner.upgrade(target_version="0001")

        # Altération de l'empreinte enregistrée en base.
        conn.committed_applied["0001"] = "0" * 64
        conn.pending_applied["0001"] = "0" * 64
        with self.assertRaises(MigrationChecksumError):
            runner.upgrade()
        with self.assertRaises(MigrationChecksumError):
            runner.downgrade()

        # Échec SQL pendant la migration 0002 : rollback et maintien de 0001 uniquement.
        failing_conn = _FakeMigrationConnection(fail_on_substring="CREATE TABLE execution_runs")
        failing_runner = MigrationRunner(failing_conn)
        self.assertEqual(failing_runner.upgrade(target_version="0001"), ("0001",))
        with self.assertRaises(RuntimeError):
            failing_runner.upgrade()
        self.assertGreaterEqual(failing_conn.rollbacks, 1)
        self.assertEqual(list(failing_runner.applied_versions().keys()), ["0001"])

    def test_rejects_invalid_upgrade_and_downgrade_arguments(self) -> None:
        conn = _FakeMigrationConnection()
        runner = MigrationRunner(conn)
        runner.upgrade()

        with self.assertRaises(MigrationError):
            runner.upgrade(target_version="9999")
        with self.assertRaises(MigrationError):
            runner.upgrade(target_version="0001")
        with self.assertRaises(MigrationError):
            runner.downgrade(target_version="0001", steps=1)
        with self.assertRaises(MigrationError):
            runner.downgrade(steps=0)
        with self.assertRaises(MigrationError):
            runner.downgrade(steps=True)  # type: ignore[arg-type]
        with self.assertRaises(MigrationError):
            runner.downgrade(target_version="9999")

        # Validation du constructeur Migration sur version 0000.
        with self.assertRaises(MigrationError):
            Migration(
                version="0000",
                name="interdite",
                up_sql="SELECT 1;",
                down_sql="SELECT 1;",
                checksum=compute_checksum("SELECT 1;"),
            )


if __name__ == "__main__":
    unittest.main()
