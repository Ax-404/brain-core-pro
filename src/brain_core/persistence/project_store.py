"""Ligne courante d'environnement, une par dépôt."""

from __future__ import annotations

from datetime import datetime, timezone

from brain_core.environnement import ProjectEnvError, ProjectLine
from brain_core.persistence.connection import ConnectionProtocol, transaction


_READ = (
    "SELECT environment, recorded_at, reason FROM project_environment WHERE repository = %s"
)
_UPSERT = (
    "INSERT INTO project_environment (repository, environment, recorded_at, reason) "
    "VALUES (%s, %s, %s, %s) ON CONFLICT (repository) DO UPDATE SET "
    "environment = EXCLUDED.environment, recorded_at = EXCLUDED.recorded_at, "
    "reason = EXCLUDED.reason"
)


class PostgresProjectStore:
    """Relit et remplace la ligne de ``project_environment``."""

    def __init__(self, connection: ConnectionProtocol) -> None:
        self._connection = connection

    def load(self, repository: str) -> ProjectLine | None:
        with transaction(self._connection):
            cursor = self._connection.cursor()
            try:
                cursor.execute(_READ, (repository,))
                row = cursor.fetchone()
            finally:
                cursor.close()
        if row is None:
            return None
        return _line(repository, row)

    def save(self, line: ProjectLine) -> None:
        if not isinstance(line, ProjectLine):
            raise ProjectEnvError("La ligne d'environnement est illisible.")
        with transaction(self._connection):
            cursor = self._connection.cursor()
            try:
                cursor.execute(
                    _UPSERT,
                    (line.repository, line.environment, line.recorded_at, line.reason),
                )
            finally:
                cursor.close()


def _line(repository: str, row: object) -> ProjectLine:
    if not isinstance(row, tuple) or len(row) != 3:
        raise ProjectEnvError("La ligne d'environnement est illisible.")
    environment, recorded_at, reason = row
    if not isinstance(environment, str) or not isinstance(reason, str):
        raise ProjectEnvError("La ligne d'environnement est illisible.")
    if not isinstance(recorded_at, datetime):
        raise ProjectEnvError("La ligne d'environnement est illisible.")
    moment = recorded_at
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return ProjectLine(repository, environment, moment, reason)
