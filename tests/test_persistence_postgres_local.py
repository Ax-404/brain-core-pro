"""Tests d'intégration sur une base PostgreSQL locale temporaire sans réseau.

L'instance PostgreSQL utilisée ici n'écoute sur aucun port TCP (``-h ""``)
et communique uniquement par socket Unix dans un répertoire temporaire.
Si les binaires PostgreSQL locaux (``initdb``, ``pg_ctl``) sont absents de
l'environnement, cette suite est ignorée proprement au profit des tests hors
réseau.
"""

from __future__ import annotations

from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import shlex
import shutil
import socket
import struct
import subprocess  # nosec B404 # liste fixe
import tempfile
import unittest
from typing import Any

from brain_core.commande import promote_main, run
from brain_core.contracts import STOP_LABEL
from brain_core.environnement import CODES, ENV_VAR
from brain_core.forge.ports import ForgeIssue
from brain_core.lecture import InvalidLectureError
from brain_core.persistence import (
    INITIAL_EMPTY_VERSION,
    ConnectionProtocol,
    MigrationRunner,
    PostgresRepository,
    VerificationEvidenceInput,
)


_PLACEHOLDER_RE = re.compile(r"%s")
_SAMPLE_SHA = "fedcba9876543210fedcba9876543210fedcba98"
_ENV_REPO = "exemple/depot"


def _journal_row(output: list[str]) -> dict[str, object]:
    for line in output:
        row = json.loads(line[line.index("{") :])
        if row.get("kind") == "environment":
            return row
    raise AssertionError("journal")


class _Halt:
    def list_issues(self, *, state: str = "open", labels: object = None) -> list[ForgeIssue]:
        del labels
        issue = ForgeIssue(1, "Arret", "arret", "lecteur", labels=(STOP_LABEL,))
        return [issue] if issue.state == state else []

    def get_issue(self, number: int) -> ForgeIssue:
        del number
        return ForgeIssue(1, "Arret", "arret", "lecteur", labels=(STOP_LABEL,))


def _find_postgres_binaries() -> tuple[Path, Path] | None:
    if hasattr(os, "geteuid") and os.geteuid() == 0:
        return None
    initdb = shutil.which("initdb")
    pg_ctl = shutil.which("pg_ctl")
    if initdb and pg_ctl:
        return Path(initdb), Path(pg_ctl)

    pg_root = Path("/usr/lib/postgresql")
    if pg_root.is_dir():
        for bin_dir in sorted(pg_root.glob("*/bin"), reverse=True):
            cand_initdb = bin_dir / "initdb"
            cand_pg_ctl = bin_dir / "pg_ctl"
            if cand_initdb.is_file() and cand_pg_ctl.is_file():
                return cand_initdb, cand_pg_ctl
    return None


class _LocalPgError(Exception):
    """Erreur retournée par le moteur PostgreSQL local."""


def _recv_exact(sock: socket.socket, size: int) -> bytes:
    chunks: list[bytes] = []
    remaining = size
    while remaining > 0:
        data = sock.recv(remaining)
        if not data:
            raise _LocalPgError("Connexion fermée prématurément par PostgreSQL local.")
        chunks.append(data)
        remaining -= len(data)
    return b"".join(chunks)


def _decode_pg_value(raw: bytes, oid: int) -> Any:
    text = raw.decode("utf-8")
    if oid == 16:  # bool
        return text == "t"
    if oid in (20, 21, 23):  # int8, int2, int4
        return int(text)
    if oid in (114, 3802):  # json, jsonb
        return json.loads(text)
    if oid == 1184:  # timestamptz
        iso = text.replace(" ", "T", 1)
        if re.search(r"[+-]\d{2}$", iso):
            iso = f"{iso}:00"
        return datetime.fromisoformat(iso)
    return text


def _encode_pg_param(value: Any) -> bytes | None:
    if value is None:
        return None
    if isinstance(value, bool):
        return b"true" if value else b"false"
    if isinstance(value, int):
        return str(value).encode("utf-8")
    return str(value).encode("utf-8")


def _convert_placeholders(query: str) -> str:
    index = 0

    def _replace(_match: re.Match[str]) -> str:
        nonlocal index
        index += 1
        return f"${index}"

    return _PLACEHOLDER_RE.sub(_replace, query)


class _LocalUnixPostgresCursor:
    def __init__(self, conn: _LocalUnixPostgresConnection) -> None:
        self._conn = conn
        self._rows: list[tuple[Any, ...]] = []
        self._cursor_index = 0
        self.closed = False

    def execute(self, query: str, params: Any = None) -> None:
        self._conn._ensure_transaction()
        if params is None:
            self._rows = self._conn._simple_query(query)
        else:
            self._rows = self._conn._extended_query(query, tuple(params))
        self._cursor_index = 0

    def fetchone(self) -> tuple[Any, ...] | None:
        if self._cursor_index >= len(self._rows):
            return None
        row = self._rows[self._cursor_index]
        self._cursor_index += 1
        return row

    def fetchall(self) -> list[tuple[Any, ...]]:
        remaining = self._rows[self._cursor_index :]
        self._cursor_index = len(self._rows)
        return remaining

    def close(self) -> None:
        self.closed = True


class _LocalUnixPostgresConnection:
    """Client DB-API minimal sur socket Unix local (protocole PostgreSQL v3)."""

    def __init__(self, socket_dir: Path, *, user: str = "postgres", database: str = "postgres") -> None:
        socket_path = socket_dir / ".s.PGSQL.5432"
        self._sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self._sock.connect(str(socket_path))
        self._in_transaction = False
        self._tx_status = "I"
        self._backend_pid: int | None = None
        self._startup(user=user, database=database)

    @property
    def transaction_status(self) -> str:
        """Statut transactionnel retourné par PostgreSQL dans ReadyForQuery ('I', 'T', 'E')."""
        return self._tx_status

    @property
    def in_transaction(self) -> bool:
        return self._in_transaction or self._tx_status != "I"

    @property
    def backend_pid(self) -> int | None:
        return self._backend_pid

    def _read_message(self) -> tuple[str, bytes]:
        header = _recv_exact(self._sock, 5)
        msg_type = chr(header[0])
        length = struct.unpack("!I", header[1:5])[0]
        payload = _recv_exact(self._sock, length - 4)
        return msg_type, payload

    def _send_message(self, msg_type: str, payload: bytes) -> None:
        frame = msg_type.encode("ascii") + struct.pack("!I", len(payload) + 4) + payload
        self._sock.sendall(frame)

    def _startup(self, *, user: str, database: str) -> None:
        body = (
            struct.pack("!I", 196608)
            + f"user\x00{user}\x00database\x00{database}\x00\x00".encode("utf-8")
        )
        self._sock.sendall(struct.pack("!I", len(body) + 4) + body)
        self._drain_until_ready()

    def _drain_until_ready(self) -> list[tuple[Any, ...]]:
        column_oids: list[int] = []
        rows: list[tuple[Any, ...]] = []
        error_message: str | None = None

        while True:
            msg_type, payload = self._read_message()
            if msg_type == "T":  # RowDescription
                field_count = struct.unpack("!H", payload[:2])[0]
                offset = 2
                column_oids = []
                for _ in range(field_count):
                    end_name = payload.index(b"\x00", offset)
                    offset = end_name + 1
                    _table_oid, _attr_num, type_oid, _type_size, _type_mod, _fmt = (
                        struct.unpack("!IHihih", payload[offset : offset + 18])
                    )
                    offset += 18
                    column_oids.append(type_oid)
            elif msg_type == "D":  # DataRow
                col_count = struct.unpack("!H", payload[:2])[0]
                offset = 2
                values: list[Any] = []
                for idx in range(col_count):
                    col_len = struct.unpack("!i", payload[offset : offset + 4])[0]
                    offset += 4
                    if col_len == -1:
                        values.append(None)
                    else:
                        raw = payload[offset : offset + col_len]
                        offset += col_len
                        values.append(_decode_pg_value(raw, column_oids[idx]))
                rows.append(tuple(values))
            elif msg_type == "K":  # BackendKeyData
                if len(payload) >= 8:
                    self._backend_pid = struct.unpack("!II", payload[:8])[0]
            elif msg_type == "E":  # ErrorResponse
                fields: dict[str, str] = {}
                offset = 0
                while offset < len(payload) and payload[offset] != 0:
                    code = chr(payload[offset])
                    end = payload.index(b"\x00", offset + 1)
                    fields[code] = payload[offset + 1 : end].decode("utf-8", errors="replace")
                    offset = end + 1
                error_message = fields.get("M", "Erreur PostgreSQL.")
            elif msg_type == "Z":  # ReadyForQuery
                if payload:
                    self._tx_status = chr(payload[0])
                if error_message is not None:
                    raise _LocalPgError(error_message)
                return rows

    def _simple_query(self, query: str) -> list[tuple[Any, ...]]:
        self._send_message("Q", query.encode("utf-8") + b"\x00")
        return self._drain_until_ready()

    def _extended_query(self, query: str, params: tuple[Any, ...]) -> list[tuple[Any, ...]]:
        pg_sql = _convert_placeholders(query)
        parse_payload = b"\x00" + pg_sql.encode("utf-8") + b"\x00" + struct.pack("!H", 0)
        self._send_message("P", parse_payload)

        encoded_params = [_encode_pg_param(value) for value in params]
        bind_parts = [
            b"\x00",  # portal sans nom
            b"\x00",  # statement sans nom
            struct.pack("!H", 0),  # formats paramètres = texte
            struct.pack("!H", len(encoded_params)),
        ]
        for raw in encoded_params:
            if raw is None:
                bind_parts.append(struct.pack("!i", -1))
            else:
                bind_parts.append(struct.pack("!i", len(raw)))
                bind_parts.append(raw)
        bind_parts.append(struct.pack("!H", 0))  # formats résultats = texte
        self._send_message("B", b"".join(bind_parts))
        self._send_message("D", b"P\x00")
        self._send_message("E", b"\x00" + struct.pack("!I", 0))
        self._send_message("S", b"")
        return self._drain_until_ready()

    def _ensure_transaction(self) -> None:
        if not self._in_transaction:
            self._simple_query("BEGIN")
            self._in_transaction = True

    def cursor(self) -> _LocalUnixPostgresCursor:
        return _LocalUnixPostgresCursor(self)

    def commit(self) -> None:
        if self._in_transaction:
            self._simple_query("COMMIT")
            self._in_transaction = False

    def rollback(self) -> None:
        if self._in_transaction:
            self._simple_query("ROLLBACK")
            self._in_transaction = False

    def close(self) -> None:
        try:
            self._send_message("X", b"")
        except OSError:
            pass
        finally:
            self._sock.close()


_PG_BINS = _find_postgres_binaries()


@unittest.skipUnless(
    _PG_BINS is not None,
    "Binaires PostgreSQL locaux (initdb/pg_ctl) indisponibles dans cet environnement.",
)
class TestPostgresLocalInstance(unittest.TestCase):
    _tmpdir: tempfile.TemporaryDirectory[str]
    _data_dir: Path
    _socket_dir: Path
    _pg_ctl: Path

    @classmethod
    def setUpClass(cls) -> None:
        assert _PG_BINS is not None  # nosec B101 # assertion de test
        initdb_bin, pg_ctl_bin = _PG_BINS
        cls._pg_ctl = pg_ctl_bin
        cls._tmpdir = tempfile.TemporaryDirectory(prefix="bcpg_")
        root = Path(cls._tmpdir.name)
        cls._data_dir = root / "pgdata"
        cls._socket_dir = root / "sock"
        cls._socket_dir.mkdir()
        log_file = root / "pg.log"

        init_res = subprocess.run(  # nosec B603 # liste fixe
            [
                str(initdb_bin),
                "-D",
                str(cls._data_dir),
                "-A",
                "trust",
                "-U",
                "postgres",
                "--no-sync",
            ],
            capture_output=True,
            text=True,
            check=False,
        )
        if init_res.returncode != 0:
            cls._tmpdir.cleanup()
            raise RuntimeError(f"Échec initdb local : {init_res.stderr}")

        start_res = subprocess.run(  # nosec B603 # liste fixe
            [
                str(pg_ctl_bin),
                "-D",
                str(cls._data_dir),
                "-l",
                str(log_file),
                "-o",
                f"-k {shlex.quote(str(cls._socket_dir))} -h ''",
                "-w",
                "start",
            ],
            capture_output=True,
            text=True,
            check=False,
        )
        if start_res.returncode != 0:
            cls._tmpdir.cleanup()
            raise RuntimeError(f"Échec démarrage PostgreSQL local : {start_res.stderr}")

    @classmethod
    def tearDownClass(cls) -> None:
        subprocess.run(  # nosec B603 # liste fixe
            [str(cls._pg_ctl), "-D", str(cls._data_dir), "-m", "immediate", "-w", "stop"],
            capture_output=True,
            text=True,
            check=False,
        )
        cls._tmpdir.cleanup()

    def _connect(self) -> _LocalUnixPostgresConnection:
        conn = _LocalUnixPostgresConnection(self._socket_dir)
        self.assertIsInstance(conn, ConnectionProtocol)
        self.addCleanup(conn.close)
        return conn

    def _public_tables(self, conn: _LocalUnixPostgresConnection) -> set[str]:
        cur = conn.cursor()
        try:
            cur.execute(
                "SELECT tablename FROM pg_tables WHERE schemaname = 'public'"
            )
            rows = cur.fetchall()
        finally:
            cur.close()
        conn.commit()
        return {str(row[0]) for row in rows}

    def _assert_not_in_transaction(
        self,
        conn: _LocalUnixPostgresConnection,
        observer: _LocalUnixPostgresConnection,
        *,
        context: str,
    ) -> None:
        self.assertFalse(
            conn.in_transaction,
            msg=f"Transaction laissée ouverte côté client après {context}.",
        )
        self.assertEqual(
            conn.transaction_status,
            "I",
            msg=f"Statut ReadyForQuery PostgreSQL différent de 'I' après {context}.",
        )
        self.assertIsNotNone(conn.backend_pid)
        cur = observer.cursor()
        try:
            cur.execute(
                "SELECT state FROM pg_stat_activity WHERE pid = %s",
                (conn.backend_pid,),
            )
            row = cur.fetchone()
        finally:
            cur.close()
        observer.commit()
        self.assertIsNotNone(row)
        assert row is not None  # nosec B101 # assertion de test
        self.assertEqual(
            str(row[0]),
            "idle",
            msg=f"Session PostgreSQL en état {row[0]!r} (attendu 'idle') après {context}.",
        )

    def test_reversible_migrations_and_constraints_and_repository(self) -> None:
        conn = self._connect()
        observer = self._connect()
        runner = MigrationRunner(conn)

        # 0. Lecture initiale des versions appliquées / en attente sans fuite de transaction.
        self.assertEqual(runner.applied_versions(), {})
        self._assert_not_in_transaction(conn, observer, context="applied_versions() initial")
        self.assertEqual(
            [m.version for m in runner.pending_migrations()],
            ["0001", "0002", "0003", "0004", "0005", "0006", "0007", "0008", "0009", "0010"],
        )
        self._assert_not_in_transaction(conn, observer, context="pending_migrations() initial")

        # 1. Montée complète 0001 -> 0007 puis idempotence (no-op).
        self.assertEqual(
            runner.upgrade(),
            ("0001", "0002", "0003", "0004", "0005", "0006", "0007", "0008", "0009", "0010"),
        )
        self._assert_not_in_transaction(conn, observer, context="upgrade() appliqué")
        self.assertEqual(runner.upgrade(), ())
        self._assert_not_in_transaction(conn, observer, context="upgrade() no-op")
        self.assertEqual(
            list(runner.applied_versions().keys()),
            ["0001", "0002", "0003", "0004", "0005", "0006", "0007", "0008", "0009", "0010"],
        )
        self._assert_not_in_transaction(conn, observer, context="applied_versions() après upgrade")
        self.assertEqual(runner.pending_migrations(), ())
        self._assert_not_in_transaction(conn, observer, context="pending_migrations() vide")
        self.assertEqual(runner.downgrade(target_version="0010"), ())
        self._assert_not_in_transaction(conn, observer, context="downgrade(target_version='0002') no-op")
        self.assertEqual(
            self._public_tables(conn),
            {
                "schema_migrations",
                "tracked_issues",
                "tracked_pull_requests",
                "execution_runs",
                "verification_evidences",
                "closure_proofs",
                "mission_loops",
                "launch_requests",
                "routing_traces",
                "launch_guard",
                "poll_cursor",
                "poll_event",
                "project_environment",
                "correction_counter",
                "correction_attempt",
            },
        )

        # 2. Descente partielle (0010 uniquement), puis descente complète vers 0000 et no-op.
        self.assertEqual(runner.downgrade(steps=1), ("0010",))
        self._assert_not_in_transaction(conn, observer, context="downgrade(steps=1)")
        self.assertEqual(
            self._public_tables(conn),
            {
                "schema_migrations",
                "tracked_issues",
                "tracked_pull_requests",
                "execution_runs",
                "verification_evidences",
                "closure_proofs",
                "mission_loops",
                "launch_requests",
                "routing_traces",
                "launch_guard",
                "poll_cursor",
                "poll_event",
                "project_environment",
            },
        )
        self.assertEqual(
            runner.downgrade(target_version=INITIAL_EMPTY_VERSION),
            ("0009", "0008", "0007", "0006", "0005", "0004", "0003", "0002", "0001"),
        )
        self._assert_not_in_transaction(conn, observer, context="downgrade(target_version='0000')")
        self.assertEqual(
            runner.downgrade(target_version=INITIAL_EMPTY_VERSION),
            (),
        )
        self._assert_not_in_transaction(
            conn,
            observer,
            context="downgrade(target_version='0000') no-op",
        )
        self.assertEqual(runner.downgrade(steps=1), ())
        self._assert_not_in_transaction(conn, observer, context="downgrade(steps=1) no-op")
        self.assertEqual(self._public_tables(conn), {"schema_migrations"})

        # 3. Réapplication par étapes 0001 puis 0002.
        self.assertEqual(runner.upgrade(target_version="0001"), ("0001",))
        self._assert_not_in_transaction(conn, observer, context="upgrade(target_version='0001')")
        self.assertEqual(runner.upgrade(), ("0002", "0003", "0004", "0005", "0006", "0007", "0008", "0009", "0010"))
        self._assert_not_in_transaction(conn, observer, context="upgrade() vers 0002")

        # 4. Vérification des contraintes CHECK directement dans PostgreSQL.
        cur = conn.cursor()
        try:
            with self.assertRaises(_LocalPgError):
                cur.execute(
                    "INSERT INTO tracked_pull_requests "
                    "(forge, repository, pr_number, title, head_branch, base_branch, state) "
                    "VALUES (%s, %s, %s, %s, %s, %s, %s)",
                    ("github", "Ax-404/brain-core-pro", 99, "Interdite", "main", "main", "open"),
                )
        finally:
            cur.close()
        conn.rollback()

        # 5. Cycle complet du dépôt PostgresRepository sur PostgreSQL réel.
        repo = PostgresRepository(conn)

        gh_issue = repo.upsert_issue(
            forge="github",
            repository="Ax-404/brain-core-pro",
            issue_number=14,
            sync_issue_number=14,
            title="Persistance PostgreSQL",
            body="Tranche 2 uniquement.",
            author="Ax-404",
            labels=("brain/mission-go",),
            url="https://forge.example.invalid/Ax-404/brain-core-pro/issues/14",
        )
        # Upsert idempotent : même id, titre mis à jour.
        gh_issue_updated = repo.upsert_issue(
            forge="github",
            repository="Ax-404/brain-core-pro",
            issue_number=14,
            sync_issue_number=14,
            title="Persistance PostgreSQL (v2)",
            body="Tranche 2 mise à jour.",
            author="Ax-404",
            labels=("brain/mission-go",),
            url="https://forge.example.invalid/Ax-404/brain-core-pro/issues/14",
        )
        self.assertEqual(gh_issue_updated.id, gh_issue.id)
        self.assertEqual(gh_issue_updated.title, "Persistance PostgreSQL (v2)")

        # Miroir secours : numéro d'issue différent, correspondance par sync_issue_number.
        gitea_issue = repo.upsert_issue(
            forge="gitea",
            repository="Ax-404/brain-core-pro",
            issue_number=88,
            sync_issue_number=14,
            title="Persistance PostgreSQL (secours)",
            body="Copie de secours.",
            author="Ax-404",
            labels=("brain/mission-go",),
        )
        self.assertNotEqual(gitea_issue.issue_number, gh_issue.issue_number)
        matched = repo.find_issues_by_sync_number(
            repository="Ax-404/brain-core-pro",
            sync_issue_number=14,
        )
        self._assert_not_in_transaction(conn, observer, context="find_issues_by_sync_number()")
        self.assertEqual([item.forge for item in matched], ["gitea", "github"])
        open_github = repo.list_issues(
            forge="github",
            repository="Ax-404/brain-core-pro",
            state="open",
        )
        self._assert_not_in_transaction(conn, observer, context="list_issues(filtré)")
        self.assertEqual([item.issue_number for item in open_github], [14])
        self.assertEqual(len(repo.list_issues()), 2)
        self._assert_not_in_transaction(conn, observer, context="list_issues()")

        pr = repo.upsert_pull_request(
            forge="github",
            repository="Ax-404/brain-core-pro",
            pr_number=21,
            issue_id=gh_issue.id,
            title="Ajouter brain_core.persistence",
            head_branch="reprise/persistance",
            base_branch="main",
            head_sha=_SAMPLE_SHA,
            state="open",
            url="https://forge.example.invalid/Ax-404/brain-core-pro/pull/21",
        )
        fetched_pr = repo.get_pull_request(
            forge="github",
            repository="Ax-404/brain-core-pro",
            pr_number=21,
        )
        self._assert_not_in_transaction(conn, observer, context="get_pull_request()")
        self.assertEqual(fetched_pr, pr)

        run = repo.record_execution_run(
            issue_id=gh_issue.id,
            pull_request_id=pr.id,
            adapter_name="null",
            branch="reprise/persistance",
            base_branch="main",
            status="noop",
            executed=False,
            summary="Exécution simulée sans appel externe.",
            reference_url="https://runs.example.invalid/1",
            verifications=(
                VerificationEvidenceInput(
                    check_name="brain-pro-ci/verification",
                    outcome="passed",
                    summary="Tests locaux PostgreSQL réussis.",
                    reference="https://ci.example.invalid/1",
                ),
            ),
        )
        evidences = repo.list_verification_evidences(execution_run_id=run.id)
        self._assert_not_in_transaction(conn, observer, context="list_verification_evidences()")
        self.assertEqual(len(evidences), 1)

        runs = repo.list_execution_runs(issue_id=gh_issue.id)
        self._assert_not_in_transaction(
            conn,
            observer,
            context="list_execution_runs(include_verifications=True)",
        )
        self.assertEqual(len(runs), 1)
        self.assertEqual(runs[0].id, run.id)
        self.assertEqual(len(runs[0].verifications), 1)
        self.assertEqual(runs[0].verifications[0].outcome, "passed")

        runs_without_verifications = repo.list_execution_runs(
            issue_id=gh_issue.id,
            include_verifications=False,
        )
        self._assert_not_in_transaction(
            conn,
            observer,
            context="list_execution_runs(include_verifications=False)",
        )
        self.assertEqual(len(runs_without_verifications), 1)
        self.assertEqual(runs_without_verifications[0].verifications, ())

        proof = repo.record_closure_proof(
            issue_id=gh_issue.id,
            pull_request_id=pr.id,
            summary="Vérifications vertes, attente de validation propriétaire.",
            valid=True,
            commit_sha=_SAMPLE_SHA,
            reasons=(),
        )
        self.assertTrue(proof.valid)
        self.assertFalse(proof.closes_automatically)

        # Contrainte DB sur closes_automatically = FALSE.
        cur = conn.cursor()
        try:
            with self.assertRaises(_LocalPgError):
                cur.execute(
                    "INSERT INTO closure_proofs "
                    "(issue_id, summary, valid, closes_automatically) "
                    "VALUES (%s, %s, TRUE, TRUE)",
                    (gh_issue.id, "Tentative de fermeture auto"),
                )
        finally:
            cur.close()
        conn.rollback()

        # L'issue reste ouverte et la preuve valide est lisible sans transaction pendante.
        still_open = repo.get_issue(
            forge="github",
            repository="Ax-404/brain-core-pro",
            issue_number=14,
        )
        self._assert_not_in_transaction(conn, observer, context="get_issue()")
        self.assertIsNotNone(still_open)
        assert still_open is not None  # nosec B101 # assertion de test
        self.assertEqual(still_open.state, "open")
        self.assertEqual(len(repo.list_closure_proofs(issue_id=gh_issue.id)), 1)
        self._assert_not_in_transaction(conn, observer, context="list_closure_proofs()")

    def test_startup_records_the_environment_once(self) -> None:
        conn = self._connect()
        MigrationRunner(conn).upgrade()
        when = datetime(2026, 12, 8, tzinfo=timezone.utc)

        def boot(environ: dict[str, str], codes: frozenset[str] = frozenset()) -> None:
            run(
                _Halt(),
                repository=_ENV_REPO,
                environ=environ,
                connection=conn,
                clock=lambda: when,
                sleep=lambda _duration: None,
                promotion_codes=codes,
            )

        with self.assertLogs("brain_core.cycle_journal", level="INFO") as absent:
            boot({})
        self.assertEqual(self._env_count(conn), 0)
        staged = _journal_row(absent.output)
        self.assertEqual(
            (staged["decision"], staged["reason"], staged.get("environment")),
            ("unchanged", "unchanged", "staging"),
        )

        with self.assertLogs("brain_core.cycle_journal", level="INFO") as missing:
            with self.assertRaises(InvalidLectureError) as refused:
                boot({ENV_VAR: "prod"})
        self.assertIn("promotion_incomplete", str(refused.exception))
        self.assertIn("brain-lecture promouvoir", str(refused.exception))
        self.assertEqual(self._env_count(conn), 0)
        self.assertEqual(_journal_row(missing.output)["reason"], "promotion_incomplete")

        with self.assertLogs("brain_core.cycle_journal", level="INFO") as incomplete:
            with self.assertRaises(SystemExit) as denied:
                promote_main(
                    "exemple",
                    "depot",
                    environ={ENV_VAR: "prod"},
                    connection=conn,
                    clock=lambda: when,
                    codes=CODES - {"recette_ok"},
                )
        self.assertEqual(denied.exception.code, 2)
        self.assertEqual(self._env_count(conn), 0)
        self.assertEqual(_journal_row(incomplete.output)["reason"], "promotion_incomplete")

        with self.assertLogs("brain_core.cycle_journal", level="INFO") as written:
            promote_main(
                "exemple",
                "depot",
                environ={ENV_VAR: "prod"},
                connection=conn,
                clock=lambda: when,
                codes=CODES,
            )
        self.assertEqual(self._env_count(conn), 1)
        self.assertEqual(_journal_row(written.output)["reason"], "promotion")
        self.assertEqual(self._env_line(conn), ("prod", "promotion"))

        with self.assertLogs("brain_core.cycle_journal", level="INFO") as again:
            promote_main(
                "exemple",
                "depot",
                environ={ENV_VAR: "prod"},
                connection=conn,
                clock=lambda: when,
                codes=CODES,
            )
        self.assertEqual(self._env_count(conn), 1)
        self.assertEqual(_journal_row(again.output)["reason"], "unchanged")

        with self.assertLogs("brain_core.cycle_journal", level="INFO") as restart:
            boot({ENV_VAR: "prod"})
        self.assertEqual(self._env_count(conn), 1)
        self.assertEqual(_journal_row(restart.output)["reason"], "unchanged")
        self.assertEqual(self._env_line(conn), ("prod", "promotion"))

        hidden = "hors-liste"
        with self.assertLogs("brain_core.cycle_journal", level="INFO") as invalid:
            with self.assertRaises(InvalidLectureError):
                boot({ENV_VAR: hidden})
        self.assertEqual(self._env_count(conn), 1)
        self.assertNotIn(hidden, "\n".join(invalid.output))
        self.assertEqual(_journal_row(invalid.output)["reason"], "unknown")
        self.assertEqual(self._env_line(conn), ("prod", "promotion"))

        cur = conn.cursor()
        try:
            cur.execute("DELETE FROM project_environment WHERE repository = %s", (_ENV_REPO,))
        finally:
            cur.close()
        conn.commit()

    def _env_count(self, conn: _LocalUnixPostgresConnection) -> int:
        cur = conn.cursor()
        try:
            cur.execute(
                "SELECT count(*) FROM project_environment WHERE repository = %s",
                (_ENV_REPO,),
            )
            row = cur.fetchone()
        finally:
            cur.close()
        conn.commit()
        assert row is not None  # nosec B101 # assertion de test
        return int(row[0])

    def _env_line(self, conn: _LocalUnixPostgresConnection) -> tuple[str, str]:
        cur = conn.cursor()
        try:
            cur.execute(
                "SELECT environment, reason FROM project_environment WHERE repository = %s",
                (_ENV_REPO,),
            )
            row = cur.fetchone()
        finally:
            cur.close()
        conn.commit()
        assert row is not None  # nosec B101 # assertion de test
        return (str(row[0]), str(row[1]))


if __name__ == "__main__":
    unittest.main()
