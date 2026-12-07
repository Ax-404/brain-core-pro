"""Dépôt PostgreSQL paramétré pour les entités de brain-core-pro."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime
import json
from typing import Any

from brain_core.persistence.connection import ConnectionProtocol, transaction
from brain_core.persistence.errors import (
    InvalidPersistenceDataError,
    PersistenceError,
)
from brain_core.persistence.models import (
    VALID_EXECUTION_STATUSES,
    VALID_VERIFICATION_OUTCOMES,
    VALID_FORGES,
    VALID_ISSUE_STATES,
    VALID_PR_STATES,
    ClosureProofRecord,
    ExecutionRunRecord,
    TrackedIssueRecord,
    TrackedPullRequestRecord,
    VerificationEvidenceInput,
    VerificationEvidenceRecord,
    require_choice,
    require_distinct_branches,
    require_non_empty_str,
    require_optional_sha40,
    require_positive_int,
    require_strict_bool,
)


def _decode_str_tuple(raw: Any, *, field_name: str) -> tuple[str, ...]:
    if isinstance(raw, str):
        try:
            parsed = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise PersistenceError(
                f"Contenu JSON invalide pour la colonne {field_name!r}."
            ) from exc
    else:
        parsed = raw

    if not isinstance(parsed, (list, tuple)) or not all(
        isinstance(item, str) for item in parsed
    ):
        raise PersistenceError(
            f"La colonne {field_name!r} doit contenir une liste JSON de chaînes."
        )
    return tuple(parsed)


def _decode_verifications(raw: Any) -> tuple[dict[str, str], ...]:
    if isinstance(raw, str):
        try:
            parsed = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise PersistenceError(
                "Contenu JSON invalide pour la colonne 'verifications'."
            ) from exc
    else:
        parsed = raw
    if not isinstance(parsed, (list, tuple)):
        raise PersistenceError("La colonne 'verifications' doit contenir une liste JSON.")
    items: list[dict[str, str]] = []
    for item in parsed:
        if not isinstance(item, dict):
            raise PersistenceError("Une vérification enregistrée est invalide.")
        check_name = item.get("check_name")
        outcome = item.get("outcome")
        summary = item.get("summary")
        if (
            not isinstance(check_name, str)
            or not check_name.strip()
            or outcome not in VALID_VERIFICATION_OUTCOMES
            or not isinstance(summary, str)
            or not summary.strip()
        ):
            raise PersistenceError("Une vérification enregistrée est invalide.")
        items.append(
            {
                "check_name": check_name,
                "outcome": str(outcome),
                "summary": summary,
            }
        )
    return tuple(items)


def _runtime_id_from_row(raw: object) -> str | None:
    if raw is None:
        return None
    if not isinstance(raw, str) or not raw.strip() or raw != raw.strip():
        raise PersistenceError("L'identifiant de tâche enregistré est invalide.")
    return raw


def _runtime_id_from_payload(raw: object) -> str | None:
    if raw is None:
        return None
    return require_non_empty_str(raw, field_name="runtime_id")


def _normalize_verifications(raw: object) -> tuple[dict[str, str], ...]:
    if not isinstance(raw, tuple):
        raise InvalidPersistenceDataError("Les vérifications doivent être un tuple.")
    normalized: list[dict[str, str]] = []
    for item in raw:
        if not isinstance(item, dict):
            raise InvalidPersistenceDataError("Une vérification enregistrée est invalide.")
        normalized.append(
            {
                "check_name": require_non_empty_str(
                    item.get("check_name"),
                    field_name="check_name",
                ),
                "outcome": require_choice(
                    item.get("outcome"),
                    allowed=VALID_VERIFICATION_OUTCOMES,
                    field_name="outcome",
                ),
                "summary": require_non_empty_str(item.get("summary"), field_name="summary"),
            }
        )
    return tuple(normalized)


def _normalize_str_sequence(
    values: Sequence[str],
    *,
    field_name: str,
) -> tuple[str, ...]:
    if isinstance(values, (str, bytes)):
        raise InvalidPersistenceDataError(
            f"Le champ {field_name!r} doit être une séquence de chaînes, pas une chaîne brute."
        )
    items = tuple(values)
    if not all(isinstance(item, str) for item in items):
        raise InvalidPersistenceDataError(
            f"Tous les éléments de {field_name!r} doivent être des chaînes."
        )
    return items


def _row_to_issue(row: tuple[Any, ...]) -> TrackedIssueRecord:
    return TrackedIssueRecord(
        id=int(row[0]),
        forge=str(row[1]),
        repository=str(row[2]),
        issue_number=int(row[3]),
        sync_issue_number=None if row[4] is None else int(row[4]),
        title=str(row[5]),
        body=str(row[6]),
        author=str(row[7]),
        state=str(row[8]),
        labels=_decode_str_tuple(row[9], field_name="labels"),
        is_pull_request=bool(row[10]),
        url=None if row[11] is None else str(row[11]),
        created_at=row[12],
        updated_at=row[13],
    )


def _row_to_pull_request(row: tuple[Any, ...]) -> TrackedPullRequestRecord:
    return TrackedPullRequestRecord(
        id=int(row[0]),
        forge=str(row[1]),
        repository=str(row[2]),
        pr_number=int(row[3]),
        issue_id=None if row[4] is None else int(row[4]),
        title=str(row[5]),
        head_branch=str(row[6]),
        base_branch=str(row[7]),
        head_sha=None if row[8] is None else str(row[8]),
        state=str(row[9]),
        url=None if row[10] is None else str(row[10]),
        created_at=row[11],
        updated_at=row[12],
    )


def _row_to_verification(row: tuple[Any, ...]) -> VerificationEvidenceRecord:
    return VerificationEvidenceRecord(
        id=int(row[0]),
        execution_run_id=int(row[1]),
        check_name=str(row[2]),
        outcome=str(row[3]),
        summary=str(row[4]),
        reference=None if row[5] is None else str(row[5]),
        recorded_at=row[6],
    )


def _row_to_execution_run(
    row: tuple[Any, ...],
    *,
    verifications: tuple[VerificationEvidenceRecord, ...] = (),
) -> ExecutionRunRecord:
    return ExecutionRunRecord(
        id=int(row[0]),
        issue_id=int(row[1]),
        pull_request_id=None if row[2] is None else int(row[2]),
        adapter_name=str(row[3]),
        branch=str(row[4]),
        base_branch=str(row[5]),
        status=str(row[6]),
        executed=bool(row[7]),
        summary=str(row[8]),
        reference_url=None if row[9] is None else str(row[9]),
        created_at=row[10],
        verifications=verifications,
    )


def _row_to_closure_proof(row: tuple[Any, ...]) -> ClosureProofRecord:
    closes_automatically = row[6]
    if closes_automatically is not False:
        raise PersistenceError(
            "Invariant violé : une preuve de clôture en base ne peut pas avoir "
            "closes_automatically=True."
        )
    return ClosureProofRecord(
        id=int(row[0]),
        issue_id=int(row[1]),
        pull_request_id=None if row[2] is None else int(row[2]),
        summary=str(row[3]),
        commit_sha=None if row[4] is None else str(row[4]),
        valid=bool(row[5]),
        closes_automatically=False,
        reasons=_decode_str_tuple(row[7], field_name="reasons"),
        recorded_at=row[8],
    )


class PostgresRepository:
    """Accès PostgreSQL paramétré pour les entités suivies par brain-core-pro."""

    def __init__(self, connection: ConnectionProtocol) -> None:
        if not isinstance(connection, ConnectionProtocol):
            raise PersistenceError(
                "La connexion fournie doit respecter ConnectionProtocol."
            )
        self._connection = connection

    def upsert_issue(
        self,
        *,
        forge: str,
        repository: str,
        issue_number: int,
        title: str,
        body: str,
        author: str,
        state: str = "open",
        labels: Sequence[str] = (),
        is_pull_request: bool = False,
        sync_issue_number: int | None = None,
        url: str | None = None,
    ) -> TrackedIssueRecord:
        """Insère ou met à jour une issue identifiée par (forge, repository, issue_number)."""
        require_choice(forge, allowed=VALID_FORGES, field_name="forge")
        require_non_empty_str(repository, field_name="repository")
        require_positive_int(issue_number, field_name="issue_number")
        if not isinstance(title, str):
            raise InvalidPersistenceDataError("Le champ 'title' doit être une chaîne.")
        if not isinstance(body, str):
            raise InvalidPersistenceDataError("Le champ 'body' doit être une chaîne.")
        require_non_empty_str(author, field_name="author")
        require_choice(state, allowed=VALID_ISSUE_STATES, field_name="state")
        normalized_labels = _normalize_str_sequence(labels, field_name="labels")
        require_strict_bool(is_pull_request, field_name="is_pull_request")
        if sync_issue_number is not None:
            require_positive_int(sync_issue_number, field_name="sync_issue_number")
        if url is not None:
            require_non_empty_str(url, field_name="url")

        query = (
            "INSERT INTO tracked_issues ("
            "forge, repository, issue_number, sync_issue_number, title, body, "
            "author, state, labels, is_pull_request, url"
            ") VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s::jsonb, %s, %s) "
            "ON CONFLICT (forge, repository, issue_number) DO UPDATE SET "
            "sync_issue_number = EXCLUDED.sync_issue_number, "
            "title = EXCLUDED.title, "
            "body = EXCLUDED.body, "
            "author = EXCLUDED.author, "
            "state = EXCLUDED.state, "
            "labels = EXCLUDED.labels, "
            "is_pull_request = EXCLUDED.is_pull_request, "
            "url = EXCLUDED.url, "
            "updated_at = NOW() "
            "RETURNING id, forge, repository, issue_number, sync_issue_number, "
            "title, body, author, state, labels, is_pull_request, url, "
            "created_at, updated_at"
        )
        params = (
            forge,
            repository,
            issue_number,
            sync_issue_number,
            title,
            body,
            author,
            state,
            json.dumps(list(normalized_labels)),
            is_pull_request,
            url,
        )
        with transaction(self._connection):
            cursor = self._connection.cursor()
            try:
                cursor.execute(query, params)
                row = cursor.fetchone()
            finally:
                cursor.close()
        if row is None:
            raise PersistenceError("Aucune ligne retournée lors de l'upsert d'issue.")
        return _row_to_issue(row)

    def get_issue(
        self,
        *,
        forge: str,
        repository: str,
        issue_number: int,
    ) -> TrackedIssueRecord | None:
        """Retourne une issue suivie ou ``None`` si elle est absente."""
        require_choice(forge, allowed=VALID_FORGES, field_name="forge")
        require_non_empty_str(repository, field_name="repository")
        require_positive_int(issue_number, field_name="issue_number")

        with transaction(self._connection):
            cursor = self._connection.cursor()
            try:
                cursor.execute(
                    "SELECT id, forge, repository, issue_number, sync_issue_number, "
                    "title, body, author, state, labels, is_pull_request, url, "
                    "created_at, updated_at "
                    "FROM tracked_issues "
                    "WHERE forge = %s AND repository = %s AND issue_number = %s",
                    (forge, repository, issue_number),
                )
                row = cursor.fetchone()
            finally:
                cursor.close()
        return None if row is None else _row_to_issue(row)

    def find_issues_by_sync_number(
        self,
        *,
        repository: str,
        sync_issue_number: int,
        forge: str | None = None,
    ) -> list[TrackedIssueRecord]:
        """Recherche les issues associées à un numéro GitHub issu d'une clé de synchronisation."""
        require_non_empty_str(repository, field_name="repository")
        require_positive_int(sync_issue_number, field_name="sync_issue_number")

        clauses = ["repository = %s", "sync_issue_number = %s"]
        params: list[Any] = [repository, sync_issue_number]
        if forge is not None:
            require_choice(forge, allowed=VALID_FORGES, field_name="forge")
            clauses.append("forge = %s")
            params.append(forge)

        query = (
            "SELECT id, forge, repository, issue_number, sync_issue_number, "  # nosec B608 # identifiants fixes
            "title, body, author, state, labels, is_pull_request, url, "
            "created_at, updated_at "
            "FROM tracked_issues "
            f"WHERE {' AND '.join(clauses)} "
            "ORDER BY forge ASC, issue_number ASC"
        )
        with transaction(self._connection):
            cursor = self._connection.cursor()
            try:
                cursor.execute(query, tuple(params))
                rows = cursor.fetchall()
            finally:
                cursor.close()
        return [_row_to_issue(row) for row in rows]

    def list_issues(
        self,
        *,
        forge: str | None = None,
        repository: str | None = None,
        state: str | None = None,
    ) -> list[TrackedIssueRecord]:
        """Liste les issues suivies selon des filtres optionnels."""
        clauses: list[str] = []
        params: list[Any] = []
        if forge is not None:
            require_choice(forge, allowed=VALID_FORGES, field_name="forge")
            clauses.append("forge = %s")
            params.append(forge)
        if repository is not None:
            require_non_empty_str(repository, field_name="repository")
            clauses.append("repository = %s")
            params.append(repository)
        if state is not None:
            require_choice(state, allowed=VALID_ISSUE_STATES, field_name="state")
            clauses.append("state = %s")
            params.append(state)

        where_sql = f" WHERE {' AND '.join(clauses)}" if clauses else ""
        query = (
            "SELECT id, forge, repository, issue_number, sync_issue_number, "  # nosec B608 # identifiants fixes
            "title, body, author, state, labels, is_pull_request, url, "
            "created_at, updated_at "
            f"FROM tracked_issues{where_sql} "
            "ORDER BY forge ASC, repository ASC, issue_number ASC"
        )
        with transaction(self._connection):
            cursor = self._connection.cursor()
            try:
                cursor.execute(query, tuple(params) if params else None)
                rows = cursor.fetchall()
            finally:
                cursor.close()
        return [_row_to_issue(row) for row in rows]

    def upsert_pull_request(
        self,
        *,
        forge: str,
        repository: str,
        pr_number: int,
        title: str,
        head_branch: str,
        base_branch: str,
        state: str = "open",
        issue_id: int | None = None,
        head_sha: str | None = None,
        url: str | None = None,
    ) -> TrackedPullRequestRecord:
        """Insère ou met à jour une pull request avec ``head_branch != base_branch``."""
        require_choice(forge, allowed=VALID_FORGES, field_name="forge")
        require_non_empty_str(repository, field_name="repository")
        require_positive_int(pr_number, field_name="pr_number")
        if not isinstance(title, str):
            raise InvalidPersistenceDataError("Le champ 'title' doit être une chaîne.")
        require_distinct_branches(
            head_branch=head_branch,
            base_branch=base_branch,
        )
        require_choice(state, allowed=VALID_PR_STATES, field_name="state")
        if issue_id is not None:
            require_positive_int(issue_id, field_name="issue_id")
        require_optional_sha40(head_sha, field_name="head_sha")
        if url is not None:
            require_non_empty_str(url, field_name="url")

        query = (
            "INSERT INTO tracked_pull_requests ("
            "forge, repository, pr_number, issue_id, title, head_branch, "
            "base_branch, head_sha, state, url"
            ") VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s) "
            "ON CONFLICT (forge, repository, pr_number) DO UPDATE SET "
            "issue_id = EXCLUDED.issue_id, "
            "title = EXCLUDED.title, "
            "head_branch = EXCLUDED.head_branch, "
            "base_branch = EXCLUDED.base_branch, "
            "head_sha = EXCLUDED.head_sha, "
            "state = EXCLUDED.state, "
            "url = EXCLUDED.url, "
            "updated_at = NOW() "
            "RETURNING id, forge, repository, pr_number, issue_id, title, "
            "head_branch, base_branch, head_sha, state, url, created_at, updated_at"
        )
        params = (
            forge,
            repository,
            pr_number,
            issue_id,
            title,
            head_branch,
            base_branch,
            head_sha,
            state,
            url,
        )
        with transaction(self._connection):
            cursor = self._connection.cursor()
            try:
                cursor.execute(query, params)
                row = cursor.fetchone()
            finally:
                cursor.close()
        if row is None:
            raise PersistenceError(
                "Aucune ligne retournée lors de l'upsert de pull request."
            )
        return _row_to_pull_request(row)

    def get_pull_request(
        self,
        *,
        forge: str,
        repository: str,
        pr_number: int,
    ) -> TrackedPullRequestRecord | None:
        """Retourne une pull request suivie ou ``None`` si elle est absente."""
        require_choice(forge, allowed=VALID_FORGES, field_name="forge")
        require_non_empty_str(repository, field_name="repository")
        require_positive_int(pr_number, field_name="pr_number")

        with transaction(self._connection):
            cursor = self._connection.cursor()
            try:
                cursor.execute(
                    "SELECT id, forge, repository, pr_number, issue_id, title, "
                    "head_branch, base_branch, head_sha, state, url, created_at, updated_at "
                    "FROM tracked_pull_requests "
                    "WHERE forge = %s AND repository = %s AND pr_number = %s",
                    (forge, repository, pr_number),
                )
                row = cursor.fetchone()
            finally:
                cursor.close()
        return None if row is None else _row_to_pull_request(row)

    def record_execution_run(
        self,
        *,
        issue_id: int,
        adapter_name: str,
        branch: str,
        base_branch: str,
        status: str,
        executed: bool,
        summary: str,
        pull_request_id: int | None = None,
        reference_url: str | None = None,
        verifications: Sequence[VerificationEvidenceInput] = (),
    ) -> ExecutionRunRecord:
        """Enregistre atomiquement une exécution et ses preuves de vérification."""
        require_positive_int(issue_id, field_name="issue_id")
        require_non_empty_str(adapter_name, field_name="adapter_name")
        require_distinct_branches(
            head_branch=branch,
            base_branch=base_branch,
            head_field="branch",
            base_field="base_branch",
        )
        require_choice(status, allowed=VALID_EXECUTION_STATUSES, field_name="status")
        require_strict_bool(executed, field_name="executed")
        require_non_empty_str(summary, field_name="summary")
        if pull_request_id is not None:
            require_positive_int(pull_request_id, field_name="pull_request_id")
        if reference_url is not None:
            require_non_empty_str(reference_url, field_name="reference_url")

        verification_items = tuple(verifications)
        if not all(
            isinstance(item, VerificationEvidenceInput) for item in verification_items
        ):
            raise InvalidPersistenceDataError(
                "Chaque vérification doit être une instance de VerificationEvidenceInput."
            )

        run_query = (
            "INSERT INTO execution_runs ("
            "issue_id, pull_request_id, adapter_name, branch, base_branch, "
            "status, executed, summary, reference_url"
            ") VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s) "
            "RETURNING id, issue_id, pull_request_id, adapter_name, branch, "
            "base_branch, status, executed, summary, reference_url, created_at"
        )
        evidence_query = (
            "INSERT INTO verification_evidences ("
            "execution_run_id, check_name, outcome, summary, reference"
            ") VALUES (%s, %s, %s, %s, %s) "
            "RETURNING id, execution_run_id, check_name, outcome, summary, "
            "reference, recorded_at"
        )
        with transaction(self._connection):
            cursor = self._connection.cursor()
            try:
                cursor.execute(
                    run_query,
                    (
                        issue_id,
                        pull_request_id,
                        adapter_name,
                        branch,
                        base_branch,
                        status,
                        executed,
                        summary,
                        reference_url,
                    ),
                )
                run_row = cursor.fetchone()
                if run_row is None:
                    raise PersistenceError(
                        "Aucune ligne retournée lors de l'enregistrement de l'exécution."
                    )
                run_id = int(run_row[0])
                recorded_evidences: list[VerificationEvidenceRecord] = []
                for item in verification_items:
                    cursor.execute(
                        evidence_query,
                        (
                            run_id,
                            item.check_name,
                            item.outcome,
                            item.summary,
                            item.reference,
                        ),
                    )
                    ev_row = cursor.fetchone()
                    if ev_row is None:
                        raise PersistenceError(
                            "Aucune ligne retournée lors de l'enregistrement d'une vérification."
                        )
                    recorded_evidences.append(_row_to_verification(ev_row))
            finally:
                cursor.close()

        return _row_to_execution_run(
            run_row,
            verifications=tuple(recorded_evidences),
        )

    def list_verification_evidences(
        self,
        *,
        execution_run_id: int,
    ) -> list[VerificationEvidenceRecord]:
        """Retourne les preuves de vérification d'une exécution donnée."""
        require_positive_int(execution_run_id, field_name="execution_run_id")

        with transaction(self._connection):
            cursor = self._connection.cursor()
            try:
                cursor.execute(
                    "SELECT id, execution_run_id, check_name, outcome, summary, "
                    "reference, recorded_at "
                    "FROM verification_evidences "
                    "WHERE execution_run_id = %s "
                    "ORDER BY recorded_at ASC, id ASC",
                    (execution_run_id,),
                )
                rows = cursor.fetchall()
            finally:
                cursor.close()
        return [_row_to_verification(row) for row in rows]

    def list_execution_runs(
        self,
        *,
        issue_id: int,
        include_verifications: bool = True,
    ) -> list[ExecutionRunRecord]:
        """Retourne les exécutions associées à une issue, des plus récentes aux plus anciennes."""
        require_positive_int(issue_id, field_name="issue_id")
        require_strict_bool(
            include_verifications,
            field_name="include_verifications",
        )

        with transaction(self._connection):
            cursor = self._connection.cursor()
            try:
                cursor.execute(
                    "SELECT id, issue_id, pull_request_id, adapter_name, branch, "
                    "base_branch, status, executed, summary, reference_url, created_at "
                    "FROM execution_runs "
                    "WHERE issue_id = %s "
                    "ORDER BY created_at DESC, id DESC",
                    (issue_id,),
                )
                run_rows = cursor.fetchall()
            finally:
                cursor.close()

        results: list[ExecutionRunRecord] = []
        for row in run_rows:
            run_id = int(row[0])
            evidences = (
                tuple(self.list_verification_evidences(execution_run_id=run_id))
                if include_verifications
                else ()
            )
            results.append(_row_to_execution_run(row, verifications=evidences))
        return results

    def record_closure_proof(
        self,
        *,
        issue_id: int,
        summary: str,
        valid: bool,
        pull_request_id: int | None = None,
        commit_sha: str | None = None,
        reasons: Sequence[str] = (),
    ) -> ClosureProofRecord:
        """Enregistre une preuve de clôture sans jamais fermer automatiquement l'issue."""
        require_positive_int(issue_id, field_name="issue_id")
        require_non_empty_str(summary, field_name="summary")
        require_strict_bool(valid, field_name="valid")
        if pull_request_id is not None:
            require_positive_int(pull_request_id, field_name="pull_request_id")
        require_optional_sha40(commit_sha, field_name="commit_sha")
        normalized_reasons = _normalize_str_sequence(reasons, field_name="reasons")

        query = (
            "INSERT INTO closure_proofs ("
            "issue_id, pull_request_id, summary, commit_sha, valid, "
            "closes_automatically, reasons"
            ") VALUES (%s, %s, %s, %s, %s, FALSE, %s::jsonb) "
            "RETURNING id, issue_id, pull_request_id, summary, commit_sha, "
            "valid, closes_automatically, reasons, recorded_at"
        )
        params = (
            issue_id,
            pull_request_id,
            summary,
            commit_sha,
            valid,
            json.dumps(list(normalized_reasons)),
        )
        with transaction(self._connection):
            cursor = self._connection.cursor()
            try:
                cursor.execute(query, params)
                row = cursor.fetchone()
            finally:
                cursor.close()
        if row is None:
            raise PersistenceError(
                "Aucune ligne retournée lors de l'enregistrement de la preuve de clôture."
            )
        return _row_to_closure_proof(row)

    def list_closure_proofs(self, *, issue_id: int) -> list[ClosureProofRecord]:
        """Retourne les preuves de clôture enregistrées pour une issue."""
        require_positive_int(issue_id, field_name="issue_id")

        with transaction(self._connection):
            cursor = self._connection.cursor()
            try:
                cursor.execute(
                    "SELECT id, issue_id, pull_request_id, summary, commit_sha, "
                    "valid, closes_automatically, reasons, recorded_at "
                    "FROM closure_proofs "
                    "WHERE issue_id = %s "
                    "ORDER BY recorded_at DESC, id DESC",
                    (issue_id,),
                )
                rows = cursor.fetchall()
            finally:
                cursor.close()
        return [_row_to_closure_proof(row) for row in rows]

    def load_open_loop(self) -> dict[str, object] | None:
        """Relit la boucle non terminée, ou None s'il n'y en a pas."""
        query = (
            "SELECT repository, issue_number, title, body, author, labels, phase, "
            "verification_passed, execution_status, executed, execution_summary, "
            "verifications, summary, runtime_id "
            "FROM mission_loops WHERE finished = FALSE "
            "ORDER BY id DESC LIMIT 1"
        )
        with transaction(self._connection):
            cursor = self._connection.cursor()
            try:
                cursor.execute(query)
                row = cursor.fetchone()
            finally:
                cursor.close()
        if row is None:
            return None
        if type(row[7]) is not bool or type(row[9]) is not bool:
            raise PersistenceError("L'état de boucle enregistré est invalide.")
        return {
            "repository": str(row[0]),
            "issue_number": int(row[1]),
            "title": str(row[2]),
            "body": str(row[3]),
            "author": str(row[4]),
            "labels": _decode_str_tuple(row[5], field_name="labels"),
            "phase": str(row[6]),
            "verification_passed": row[7],
            "execution_status": None if row[8] is None else str(row[8]),
            "executed": row[9],
            "execution_summary": None if row[10] is None else str(row[10]),
            "verifications": _decode_verifications(row[11]),
            "summary": str(row[12]),
            "runtime_id": _runtime_id_from_row(row[13]),
        }

    def save_open_loop(self, payload: dict[str, object]) -> None:
        """Enregistre l'unique boucle ouverte, ou la marque terminée."""
        repository = require_non_empty_str(payload.get("repository"), field_name="repository")
        issue_number = require_positive_int(payload.get("issue_number"), field_name="issue_number")
        title = payload.get("title")
        body = payload.get("body")
        if not isinstance(title, str) or not isinstance(body, str):
            raise InvalidPersistenceDataError("Le titre et le corps doivent être des chaînes.")
        author = require_non_empty_str(payload.get("author"), field_name="author")
        labels = payload.get("labels")
        if not isinstance(labels, tuple):
            raise InvalidPersistenceDataError("Les étiquettes doivent être un tuple.")
        normalized_labels = _normalize_str_sequence(labels, field_name="labels")
        phase = require_choice(
            payload.get("phase"),
            allowed=frozenset(
                {"authorization", "execution", "verification", "closure"}
            ),
            field_name="phase",
        )
        verification_passed = require_strict_bool(
            payload.get("verification_passed"),
            field_name="verification_passed",
        )
        finished = require_strict_bool(payload.get("finished"), field_name="finished")
        executed = require_strict_bool(payload.get("executed"), field_name="executed")
        execution_status = payload.get("execution_status")
        if execution_status is not None:
            execution_status = require_choice(
                execution_status,
                allowed=VALID_EXECUTION_STATUSES,
                field_name="execution_status",
            )
        execution_summary = payload.get("execution_summary")
        if execution_summary is not None:
            execution_summary = require_non_empty_str(
                execution_summary,
                field_name="execution_summary",
            )
        verifications = _normalize_verifications(payload.get("verifications", ()))
        if execution_status is None and verifications:
            raise InvalidPersistenceDataError(
                "Une vérification exige un résultat d'exécution."
            )
        summary = require_non_empty_str(payload.get("summary"), field_name="summary")
        runtime_id = _runtime_id_from_payload(payload.get("runtime_id"))
        values = (
            repository,
            issue_number,
            title,
            body,
            author,
            json.dumps(list(normalized_labels)),
            phase,
            verification_passed,
            finished,
            execution_status,
            executed,
            execution_summary,
            json.dumps(list(verifications)),
            summary,
            runtime_id,
        )
        with transaction(self._connection):
            cursor = self._connection.cursor()
            try:
                cursor.execute(
                    "SELECT id FROM mission_loops WHERE finished = FALSE ORDER BY id DESC LIMIT 1"
                )
                existing = cursor.fetchone()
                if existing is None:
                    cursor.execute(
                        "INSERT INTO mission_loops ("
                        "repository, issue_number, title, body, author, labels, phase, "
                        "verification_passed, finished, execution_status, executed, "
                        "execution_summary, verifications, summary, runtime_id"
                        ") VALUES (%s, %s, %s, %s, %s, %s::jsonb, %s, %s, %s, %s, %s, %s, "
                        "%s::jsonb, %s, %s)",
                        values,
                    )
                else:
                    cursor.execute(
                        "UPDATE mission_loops SET "
                        "repository = %s, issue_number = %s, title = %s, body = %s, "
                        "author = %s, labels = %s::jsonb, phase = %s, "
                        "verification_passed = %s, finished = %s, execution_status = %s, "
                        "executed = %s, execution_summary = %s, verifications = %s::jsonb, "
                        "summary = %s, runtime_id = %s, "
                        "updated_at = NOW() WHERE id = %s",
                        (*values, int(existing[0])),
                    )
            finally:
                cursor.close()

    def load_held_launch(self) -> dict[str, object] | None:
        """Relit la demande retenue, ou None s'il n'y en a pas."""
        query = (
            "SELECT repository, issue_number, title, body, author, labels, state, "
            "hold_until, summary FROM launch_requests WHERE state = 'held' "
            "ORDER BY id DESC LIMIT 1"
        )
        with transaction(self._connection):
            cursor = self._connection.cursor()
            try:
                cursor.execute(query)
                row = cursor.fetchone()
            finally:
                cursor.close()
        if row is None:
            return None
        hold_until = row[7]
        if not isinstance(hold_until, datetime) or hold_until.tzinfo is None:
            raise PersistenceError("L'échéance de retenue est invalide.")
        return {
            "repository": str(row[0]),
            "issue_number": int(row[1]),
            "title": str(row[2]),
            "body": str(row[3]),
            "author": str(row[4]),
            "labels": _decode_str_tuple(row[5], field_name="labels"),
            "state": str(row[6]),
            "hold_until": hold_until,
            "summary": str(row[8]),
        }

    def save_launch(self, payload: dict[str, object]) -> None:
        """Enregistre une décision préparée, ou l'unique demande retenue."""
        repository = require_non_empty_str(payload.get("repository"), field_name="repository")
        issue_number = require_positive_int(payload.get("issue_number"), field_name="issue_number")
        title = payload.get("title")
        body = payload.get("body")
        if not isinstance(title, str) or not isinstance(body, str):
            raise InvalidPersistenceDataError("Le titre et le corps doivent être des chaînes.")
        author = require_non_empty_str(payload.get("author"), field_name="author")
        labels = payload.get("labels")
        if not isinstance(labels, tuple):
            raise InvalidPersistenceDataError("Les étiquettes doivent être un tuple.")
        normalized_labels = _normalize_str_sequence(labels, field_name="labels")
        state = require_choice(
            payload.get("state"),
            allowed=frozenset({"held", "prepared"}),
            field_name="state",
        )
        hold_until = payload.get("hold_until")
        if state == "held":
            if not isinstance(hold_until, datetime) or hold_until.tzinfo is None:
                raise InvalidPersistenceDataError("La retenue exige une échéance consciente.")
        elif hold_until is not None:
            raise InvalidPersistenceDataError("Une décision préparée n'a pas d'échéance.")
        summary = require_non_empty_str(payload.get("summary"), field_name="summary")
        values = (
            repository,
            issue_number,
            title,
            body,
            author,
            json.dumps(list(normalized_labels)),
            state,
            hold_until,
            summary,
        )
        with transaction(self._connection):
            cursor = self._connection.cursor()
            try:
                if state == "held":
                    cursor.execute(
                        "SELECT id, repository, issue_number FROM launch_requests "
                        "WHERE state = 'held' ORDER BY id DESC LIMIT 1"
                    )
                else:
                    cursor.execute(
                        "SELECT id, repository, issue_number FROM launch_requests "
                        "WHERE state = 'held' AND repository = %s AND issue_number = %s",
                        (repository, issue_number),
                    )
                existing = cursor.fetchone()
                if (
                    existing is not None
                    and state == "held"
                    and (str(existing[1]) != repository or int(existing[2]) != issue_number)
                ):
                    raise PersistenceError("Une seule demande retenue.")
                if existing is None:
                    cursor.execute(
                        "INSERT INTO launch_requests ("
                        "repository, issue_number, title, body, author, labels, state, "
                        "hold_until, summary"
                        ") VALUES (%s, %s, %s, %s, %s, %s::jsonb, %s, %s, %s)",
                        values,
                    )
                else:
                    cursor.execute(
                        "UPDATE launch_requests SET "
                        "repository = %s, issue_number = %s, title = %s, body = %s, "
                        "author = %s, labels = %s::jsonb, state = %s, hold_until = %s, "
                        "summary = %s, updated_at = NOW() WHERE id = %s",
                        (*values, int(existing[0])),
                    )
            finally:
                cursor.close()

    def save_routing_trace(self, payload: dict[str, object]) -> None:
        """Enregistre une trace de routage déjà acceptée, sans secret."""
        repository = require_non_empty_str(payload.get("repository"), field_name="repository")
        if "://" in repository:
            raise InvalidPersistenceDataError("Le dépôt ne peut pas porter d'adresse.")
        issue_number = require_positive_int(payload.get("issue_number"), field_name="issue_number")
        proposal = require_choice(
            payload.get("proposal"),
            allowed=frozenset({"default", "grok-4.7"}),
            field_name="proposal",
        )
        choice = require_choice(
            payload.get("choice"),
            allowed=frozenset({"default", "grok-4.7"}),
            field_name="choice",
        )
        gap = require_choice(
            payload.get("gap"),
            allowed=frozenset({"", "choix-different"}),
            field_name="gap",
        )
        reason = payload.get("reason")
        if reason is not None:
            reason = require_non_empty_str(reason, field_name="reason")
            if "://" in reason:
                raise InvalidPersistenceDataError("La raison ne peut pas porter d'adresse.")
        if gap == "choix-different" and reason is None:
            raise InvalidPersistenceDataError("Un écart exige une raison.")
        if gap == "" and choice != proposal:
            raise InvalidPersistenceDataError("L'écart ne correspond pas au choix.")
        if gap == "choix-different" and choice == proposal:
            raise InvalidPersistenceDataError("L'écart ne correspond pas au choix.")
        author_model = require_choice(
            payload.get("author_model"),
            allowed=frozenset({"default", "grok-4.7"}),
            field_name="author_model",
        )
        if author_model != choice:
            raise InvalidPersistenceDataError("Le modèle de l'auteur est le choix.")
        reviewer_model = require_non_empty_str(
            payload.get("reviewer_model"),
            field_name="reviewer_model",
        )
        same_model = reviewer_model.casefold() in {
            author_model.casefold(),
            proposal.casefold(),
        }
        if "://" in reviewer_model or same_model:
            raise InvalidPersistenceDataError(
                "Le modèle du relecteur doit différer de celui de l'auteur."
            )
        explicit_validation = require_strict_bool(
            payload.get("explicit_validation"),
            field_name="explicit_validation",
        )
        if choice != "default" and not explicit_validation:
            raise InvalidPersistenceDataError(
                "Un choix risqué exige une validation explicite."
            )
        with transaction(self._connection):
            cursor = self._connection.cursor()
            try:
                cursor.execute(
                    "INSERT INTO routing_traces ("
                    "repository, issue_number, proposal, choice, gap, reason, "
                    "author_model, reviewer_model, explicit_validation"
                    ") VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)",
                    (
                        repository,
                        issue_number,
                        proposal,
                        choice,
                        gap,
                        reason,
                        author_model,
                        reviewer_model,
                        explicit_validation,
                    ),
                )
            finally:
                cursor.close()
