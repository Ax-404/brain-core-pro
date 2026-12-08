"""Tests unitaires hors réseau pour la configuration et les migrations PostgreSQL."""

from __future__ import annotations

import importlib.resources
import importlib.util
import re
import shutil
import subprocess  # nosec B404 # liste fixe
import sys
import tempfile
import tomllib
import unittest
import zipfile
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
    transaction,
)


class _FakeMigrationCursor:
    def __init__(self, conn: _FakeMigrationConnection) -> None:
        self._conn = conn
        self._rows: list[tuple[Any, ...]] = []
        self.closed = False

    def execute(self, query: str, params: Any = None) -> None:
        self._conn.in_transaction = True
        self._conn.executed.append((query, params))
        normalized = " ".join(query.strip().split())

        if self._conn.fail_on_substring and self._conn.fail_on_substring in query:
            raise RuntimeError("Erreur SQL simulée.")

        if normalized.startswith(f"CREATE TABLE IF NOT EXISTS {SCHEMA_MIGRATIONS_TABLE}"):
            self._conn.tracking_table_created = True
            self._rows = []
            return

        if normalized.startswith(
            f"SELECT version, checksum FROM {SCHEMA_MIGRATIONS_TABLE}"  # nosec B608 # identifiants fixes
        ):
            self._rows = [
                (version, checksum)
                for version, checksum in sorted(self._conn.pending_applied.items())
            ]
            return

        if normalized.startswith(f"INSERT INTO {SCHEMA_MIGRATIONS_TABLE}"):
            assert params is not None  # nosec B101 # assertion de test
            version, _name, checksum = params
            self._conn.pending_applied[str(version)] = str(checksum)
            self._rows = []
            return

        if normalized.startswith(f"DELETE FROM {SCHEMA_MIGRATIONS_TABLE}"):  # nosec B608 # identifiants fixes
            assert params is not None  # nosec B101 # assertion de test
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
    def __init__(self, *, fail_on_substring: str | None = None, autocommit: bool = False) -> None:
        self.committed_applied: dict[str, str] = {}
        self.pending_applied: dict[str, str] = {}
        self.tracking_table_created = False
        self.commits = 0
        self.rollbacks = 0
        self.in_transaction = False
        self.autocommit = autocommit
        self.closed = False
        self.executed: list[tuple[str, Any]] = []
        self.fail_on_substring = fail_on_substring

    def cursor(self) -> _FakeMigrationCursor:
        return _FakeMigrationCursor(self)

    def commit(self) -> None:
        self.committed_applied = dict(self.pending_applied)
        self.in_transaction = False
        self.commits += 1

    def rollback(self) -> None:
        self.pending_applied = dict(self.committed_applied)
        self.in_transaction = False
        self.rollbacks += 1

    def close(self) -> None:
        self.closed = True


class TestDatabaseConfig(unittest.TestCase):
    def test_from_env_reads_dsn_and_redacts_credentials(self) -> None:
        secret_part = "secret-factice-exemple"  # nosec B105 # valeur factice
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
        secret_part = "valeur-factice-masquee"  # nosec B105 # valeur factice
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
        default_migrations = load_migrations()
        migrations = load_migrations(MIGRATIONS_DIR)
        self.assertEqual(default_migrations, migrations)
        self.assertEqual(MIGRATIONS_DIR.name, "sql")
        self.assertFalse(
            (MIGRATIONS_DIR.parent / "migrations").is_dir(),
            msg="Aucun répertoire 'migrations/' ne doit entrer en collision avec migrations.py.",
        )

        # Les ressources SQL doivent être accessibles via importlib.resources.
        sql_resources = importlib.resources.files("brain_core.persistence").joinpath("sql")
        self.assertTrue(sql_resources.is_dir())
        resource_names = sorted(
            entry.name for entry in sql_resources.iterdir() if entry.name.endswith(".sql")
        )
        self.assertGreaterEqual(len(resource_names), 4)

        self.assertGreaterEqual(len(migrations), 2)
        self.assertEqual(migrations[0].version, "0001")
        self.assertEqual(
            [m.version for m in migrations],
            [f"{idx:04d}" for idx in range(1, len(migrations) + 1)],
        )

        create_table_re = re.compile(r"CREATE\s+TABLE\s+([a-z_][a-z0-9_]*)", re.IGNORECASE)
        add_column_re = re.compile(r"ADD\s+COLUMN\s+([a-z_][a-z0-9_]*)", re.IGNORECASE)
        for migration in migrations:
            self.assertEqual(migration.checksum, compute_checksum(migration.up_sql))
            # Aucune donnée importée dans les migrations.
            self.assertNotRegex(migration.up_sql, r"(?i)\bINSERT\s+INTO\b")
            created_tables = create_table_re.findall(migration.up_sql)
            added_columns = add_column_re.findall(migration.up_sql)
            self.assertTrue(created_tables or added_columns)
            for table_name in created_tables:
                self.assertIn(
                    f"DROP TABLE IF EXISTS {table_name}",
                    migration.down_sql,
                    msg=f"La descente de {migration.version} doit supprimer {table_name}.",
                )
            for column_name in added_columns:
                self.assertIn(
                    f"DROP COLUMN IF EXISTS {column_name}",
                    migration.down_sql,
                    msg=f"La descente de {migration.version} doit retirer {column_name}.",
                )

    def test_pyproject_declares_sql_package_data(self) -> None:
        repo_root = Path(__file__).resolve().parent.parent
        pyproject = tomllib.loads((repo_root / "pyproject.toml").read_text(encoding="utf-8"))
        package_data = (
            pyproject.get("tool", {})
            .get("setuptools", {})
            .get("package-data", {})
        )
        self.assertIn("sql/*.sql", package_data.get("brain_core.persistence", ()))

    @unittest.skipUnless(
        importlib.util.find_spec("setuptools") is not None,
        "setuptools indisponible dans l'interpréteur de test.",
    )
    def test_migrations_packaged_and_loadable_from_non_editable_wheel(self) -> None:
        repo_root = Path(__file__).resolve().parent.parent
        with tempfile.TemporaryDirectory(prefix="bc_wheel_") as tmpdir:
            tmp_path = Path(tmpdir)
            pkg_src = tmp_path / "pkg"
            pkg_src.mkdir()
            shutil.copy2(repo_root / "pyproject.toml", pkg_src / "pyproject.toml")
            shutil.copy2(repo_root / "README.md", pkg_src / "README.md")
            shutil.copytree(
                repo_root / "src",
                pkg_src / "src",
                ignore=shutil.ignore_patterns("__pycache__", "*.pyc"),
            )

            wheel_dir = tmp_path / "wheels"
            wheel_dir.mkdir()
            build_res = subprocess.run(  # nosec B603 # liste fixe
                [
                    sys.executable,
                    "-c",
                    (
                        "from setuptools import build_meta; "
                        f"build_meta.build_wheel({str(wheel_dir)!r})"
                    ),
                ],
                cwd=pkg_src,
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(build_res.returncode, 0, msg=build_res.stderr)

            wheels = list(wheel_dir.glob("*.whl"))
            self.assertEqual(len(wheels), 1)
            with zipfile.ZipFile(wheels[0]) as zf:
                names = set(zf.namelist())
                self.assertIn("brain_core/persistence/sql/0001_initial_schema.up.sql", names)
                self.assertIn("brain_core/persistence/sql/0001_initial_schema.down.sql", names)
                self.assertIn("brain_core/persistence/sql/0002_execution_and_closure.up.sql", names)
                self.assertIn("brain_core/persistence/sql/0002_execution_and_closure.down.sql", names)
                self.assertFalse(
                    any(name.startswith("brain_core/persistence/migrations/") for name in names),
                )

                installed_dir = tmp_path / "installed"
                zf.extractall(installed_dir)

            probe = subprocess.run(  # nosec B603 # liste fixe
                [
                    sys.executable,
                    "-I",
                    "-c",
                    (
                        "import json, sys; "
                        f"sys.path.insert(0, {str(installed_dir)!r}); "
                        "import brain_core.persistence as p; "
                        "loaded = p.load_migrations(); "
                        "print(json.dumps({'file': p.__file__, 'versions': [m.version for m in loaded]}))"
                    ),
                ],
                cwd=tmp_path,
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(probe.returncode, 0, msg=probe.stderr)
            self.assertIn(str(installed_dir), probe.stdout)
            versions = '"versions": [' + ", ".join(f'"{i:04d}"' for i in range(1, 12)) + "]"
            self.assertIn(versions, probe.stdout)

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
        self.assertEqual(
            [m.version for m in runner.pending_migrations()],
            ["0001", "0002", "0003", "0004", "0005", "0006", "0007", "0008", "0009", "0010", "0011"],
        )

        # Montée partielle jusqu'à 0001.
        self.assertEqual(runner.upgrade(target_version="0001"), ("0001",))
        self.assertEqual(list(runner.applied_versions().keys()), ["0001"])
        self.assertEqual(
            [m.version for m in runner.pending_migrations()],
            ["0002", "0003", "0004", "0005", "0006", "0007", "0008", "0009", "0010", "0011"],
        )

        # Montée complète puis réexécution idempotente.
        self.assertEqual(
            runner.upgrade(),
            ("0002", "0003", "0004", "0005", "0006", "0007", "0008", "0009", "0010", "0011"),
        )
        self.assertFalse(conn.in_transaction)
        self.assertEqual(runner.upgrade(), ())
        self.assertFalse(conn.in_transaction)
        self.assertEqual(
            list(runner.applied_versions().keys()),
            ["0001", "0002", "0003", "0004", "0005", "0006", "0007", "0008", "0009", "0010", "0011"],
        )
        self.assertFalse(conn.in_transaction)
        self.assertEqual(runner.pending_migrations(), ())
        self.assertFalse(conn.in_transaction)

        # Descente sans effet sur la version courante.
        self.assertEqual(runner.downgrade(target_version="0011"), ())
        self.assertFalse(conn.in_transaction)

        # Descente d'un cran par défaut (0010 seulement).
        self.assertEqual(runner.downgrade(), ("0011",))
        self.assertFalse(conn.in_transaction)
        self.assertEqual(
            list(runner.applied_versions().keys()),
            ["0001", "0002", "0003", "0004", "0005", "0006", "0007", "0008", "0009", "0010"],
        )
        self.assertFalse(conn.in_transaction)

        # Remontée puis descente complète vers 0000 puis descente sans effet.
        self.assertEqual(runner.upgrade(), ("0011",))
        self.assertEqual(
            runner.downgrade(target_version=INITIAL_EMPTY_VERSION),
            ("0011", "0010", "0009", "0008", "0007", "0006", "0005", "0004", "0003", "0002", "0001"),
        )
        self.assertFalse(conn.in_transaction)
        self.assertEqual(runner.downgrade(target_version=INITIAL_EMPTY_VERSION), ())
        self.assertFalse(conn.in_transaction)
        self.assertEqual(runner.downgrade(steps=1), ())
        self.assertFalse(conn.in_transaction)
        self.assertEqual(runner.applied_versions(), {})
        self.assertFalse(conn.in_transaction)

    def test_transaction_context_respects_autocommit(self) -> None:
        auto_conn = _FakeMigrationConnection(autocommit=True)
        with transaction(auto_conn):
            cursor = auto_conn.cursor()
            cursor.close()
        self.assertEqual(auto_conn.commits, 0)
        self.assertEqual(auto_conn.rollbacks, 0)

        with self.assertRaises(RuntimeError):
            with transaction(auto_conn):
                raise RuntimeError("Erreur avec autocommit")
        self.assertEqual(auto_conn.rollbacks, 0)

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
