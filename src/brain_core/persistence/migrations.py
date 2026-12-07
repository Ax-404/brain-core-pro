"""Chargement et exécution de migrations PostgreSQL réversibles à partir de 0001."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
import hashlib
from importlib import resources
from importlib.resources.abc import Traversable
from pathlib import Path
import re

from brain_core.persistence.connection import ConnectionProtocol, transaction
from brain_core.persistence.errors import MigrationChecksumError, MigrationError


MIGRATIONS_PACKAGE = "brain_core.persistence"
MIGRATIONS_SUBDIR = "sql"
MIGRATIONS_DIR = Path(__file__).resolve().parent / MIGRATIONS_SUBDIR
SCHEMA_MIGRATIONS_TABLE = "schema_migrations"
INITIAL_EMPTY_VERSION = "0000"

_VERSION_RE = re.compile(r"^\d{4}$")
_MIGRATION_FILE_RE = re.compile(r"^(\d{4})_([a-z0-9_]+)\.(up|down)\.sql$")

_CREATE_SCHEMA_MIGRATIONS_SQL = f"""
CREATE TABLE IF NOT EXISTS {SCHEMA_MIGRATIONS_TABLE} (
    version TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    checksum TEXT NOT NULL,
    applied_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
""".strip()


def compute_checksum(sql: str) -> str:
    """Calcule l'empreinte SHA-256 normalisée d'un script SQL."""
    normalized = sql.replace("\r\n", "\n").strip()
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class Migration:
    """Paire réversible (montée et descente) d'une migration SQL PostgreSQL."""

    version: str
    name: str
    up_sql: str
    down_sql: str
    checksum: str

    def __post_init__(self) -> None:
        if not isinstance(self.version, str) or not _VERSION_RE.fullmatch(self.version):
            raise MigrationError(
                f"Version de migration invalide : {self.version!r} (4 chiffres attendus)."
            )
        if self.version == INITIAL_EMPTY_VERSION:
            raise MigrationError("La numérotation des migrations doit commencer à 0001.")
        if not isinstance(self.name, str) or not self.name.strip():
            raise MigrationError("Le nom d'une migration ne peut pas être vide.")
        if not isinstance(self.up_sql, str) or not self.up_sql.strip():
            raise MigrationError(
                f"La migration {self.version} doit contenir un script de montée non vide."
            )
        if not isinstance(self.down_sql, str) or not self.down_sql.strip():
            raise MigrationError(
                f"La migration {self.version} doit contenir un script de descente non vide."
            )
        expected = compute_checksum(self.up_sql)
        if self.checksum != expected:
            raise MigrationError(
                f"L'empreinte de la migration {self.version} ne correspond pas au script de montée."
            )


def _validate_migration_sequence(migrations: Sequence[Migration]) -> tuple[Migration, ...]:
    if not migrations:
        raise MigrationError("Aucune migration trouvée.")

    ordered = tuple(sorted(migrations, key=lambda item: item.version))
    seen_versions: set[str] = set()
    for expected_index, migration in enumerate(ordered, start=1):
        if migration.version in seen_versions:
            raise MigrationError(
                f"Version de migration en double : {migration.version}."
            )
        seen_versions.add(migration.version)
        expected_version = f"{expected_index:04d}"
        if migration.version != expected_version:
            raise MigrationError(
                "La numérotation des migrations doit commencer à 0001 sans trou "
                f"(attendu {expected_version}, trouvé {migration.version})."
            )
    return ordered


def _default_migrations_root() -> Traversable:
    return resources.files(MIGRATIONS_PACKAGE).joinpath(MIGRATIONS_SUBDIR)


def load_migrations(directory: Path | str | None = None) -> tuple[Migration, ...]:
    """Charge et valide les paires ``NNNN_nom.up.sql`` / ``NNNN_nom.down.sql``."""
    root: Traversable = _default_migrations_root() if directory is None else Path(directory)
    if not root.is_dir():
        raise MigrationError(f"Répertoire de migrations introuvable : {root}.")

    sql_files = sorted(
        (entry for entry in root.iterdir() if entry.is_file() and entry.name.endswith(".sql")),
        key=lambda entry: entry.name,
    )
    grouped: dict[str, dict[str, tuple[str, Traversable]]] = {}
    for file_entry in sql_files:
        match = _MIGRATION_FILE_RE.fullmatch(file_entry.name)
        if match is None:
            raise MigrationError(
                f"Nom de fichier de migration non conforme : {file_entry.name!r}."
            )
        version, name, direction = match.groups()
        if version == INITIAL_EMPTY_VERSION:
            raise MigrationError("La numérotation des migrations doit commencer à 0001.")
        bucket = grouped.setdefault(version, {})
        if direction in bucket:
            raise MigrationError(
                f"Fichier {direction} en double pour la version {version}."
            )
        bucket[direction] = (name, file_entry)

    migrations: list[Migration] = []
    for version in sorted(grouped):
        bucket = grouped[version]
        if "up" not in bucket or "down" not in bucket:
            raise MigrationError(
                f"La migration {version} doit posséder à la fois un fichier .up.sql et .down.sql."
            )
        up_name, up_entry = bucket["up"]
        down_name, down_entry = bucket["down"]
        if up_name != down_name:
            raise MigrationError(
                f"Noms incohérents pour la migration {version} : {up_name!r} vs {down_name!r}."
            )
        up_sql = up_entry.read_text(encoding="utf-8")
        down_sql = down_entry.read_text(encoding="utf-8")
        if not up_sql.strip():
            raise MigrationError(f"Le script de montée est vide : {up_entry.name}.")
        if not down_sql.strip():
            raise MigrationError(f"Le script de descente est vide : {down_entry.name}.")
        migrations.append(
            Migration(
                version=version,
                name=up_name,
                up_sql=up_sql,
                down_sql=down_sql,
                checksum=compute_checksum(up_sql),
            )
        )

    return _validate_migration_sequence(migrations)


def assert_migration_names(names: Sequence[object]) -> tuple[str, ...]:
    """Rend les versions si les noms forment des paires complètes depuis 0001."""
    return _versions_of(_group_names(names))


def _group_names(names: Sequence[object]) -> dict[str, dict[str, str]]:
    if isinstance(names, str) or not isinstance(names, Sequence):
        raise MigrationError("La liste des migrations est illisible.")
    grouped: dict[str, dict[str, str]] = {}
    for raw in names:
        _store_name(grouped, raw)
    return grouped


def _store_name(grouped: dict[str, dict[str, str]], raw: object) -> None:
    if not isinstance(raw, str):
        raise MigrationError("La liste des migrations est illisible.")
    match = _MIGRATION_FILE_RE.fullmatch(raw)
    if match is None:
        raise MigrationError("Nom de fichier de migration non conforme.")
    version, name, direction = match.groups()
    if version == INITIAL_EMPTY_VERSION:
        raise MigrationError("La numérotation des migrations doit commencer à 0001.")
    bucket = grouped.setdefault(version, {})
    if direction in bucket:
        raise MigrationError("Fichier de migration en double.")
    bucket[direction] = name


def _versions_of(grouped: dict[str, dict[str, str]]) -> tuple[str, ...]:
    if not grouped:
        raise MigrationError("Aucune migration trouvée.")
    versions = tuple(sorted(grouped))
    for index, version in enumerate(versions, start=1):
        _require_pair(grouped[version], version, f"{index:04d}")
    return versions


def _require_pair(bucket: dict[str, str], version: str, expected: str) -> None:
    if version != expected:
        raise MigrationError(
            "La numérotation des migrations doit commencer à 0001 sans trou."
        )
    if tuple(sorted(bucket)) != ("down", "up"):
        raise MigrationError(
            "La migration doit posséder un fichier .up.sql et .down.sql."
        )
    if bucket["down"] != bucket["up"]:
        raise MigrationError("Noms incohérents pour la migration.")


class MigrationRunner:
    """Exécuteur transactionnel de migrations PostgreSQL montantes et descendantes."""

    def __init__(
        self,
        connection: ConnectionProtocol,
        *,
        migrations: Sequence[Migration] | None = None,
    ) -> None:
        if not isinstance(connection, ConnectionProtocol):
            raise MigrationError(
                "La connexion fournie doit respecter ConnectionProtocol."
            )
        self._connection = connection
        loaded = load_migrations() if migrations is None else _validate_migration_sequence(migrations)
        self._migrations: tuple[Migration, ...] = loaded
        self._by_version: dict[str, Migration] = {
            migration.version: migration for migration in loaded
        }

    @property
    def migrations(self) -> tuple[Migration, ...]:
        """Retourne l'ensemble ordonné des migrations connues."""
        return self._migrations

    def ensure_tracking_table(self) -> None:
        """Crée la table ``schema_migrations`` si elle n'existe pas encore."""
        with transaction(self._connection):
            cursor = self._connection.cursor()
            try:
                cursor.execute(_CREATE_SCHEMA_MIGRATIONS_SQL)
            finally:
                cursor.close()

    def applied_versions(self) -> dict[str, str]:
        """Retourne ``{version: checksum}`` pour les migrations déjà appliquées."""
        self.ensure_tracking_table()
        with transaction(self._connection):
            cursor = self._connection.cursor()
            try:
                cursor.execute(
                    f"SELECT version, checksum FROM {SCHEMA_MIGRATIONS_TABLE} "  # nosec B608 # identifiants fixes
                    "ORDER BY version ASC"
                )
                rows = cursor.fetchall()
            finally:
                cursor.close()
        return {str(row[0]): str(row[1]) for row in rows}

    def verify_applied_checksums(
        self,
        applied: dict[str, str] | None = None,
    ) -> dict[str, str]:
        """Vérifie que chaque migration appliquée correspond à son empreinte attendue."""
        current = self.applied_versions() if applied is None else applied
        for version, recorded_checksum in current.items():
            migration = self._by_version.get(version)
            if migration is None:
                raise MigrationChecksumError(
                    f"La version appliquée {version!r} est absente des migrations locales."
                )
            if recorded_checksum != migration.checksum:
                raise MigrationChecksumError(
                    f"Empreinte divergente pour la migration {version!r}."
                )
        return current

    def pending_migrations(self) -> tuple[Migration, ...]:
        """Retourne les migrations non encore appliquées, dans l'ordre croissant."""
        applied = self.verify_applied_checksums()
        return tuple(
            migration
            for migration in self._migrations
            if migration.version not in applied
        )

    def upgrade(self, *, target_version: str | None = None) -> tuple[str, ...]:
        """Applique les migrations en attente jusqu'à ``target_version`` (ou toutes)."""
        applied = self.verify_applied_checksums()
        if target_version is not None:
            if not isinstance(target_version, str) or target_version not in self._by_version:
                raise MigrationError(
                    f"Version cible inconnue pour la montée : {target_version!r}."
                )
            if applied and target_version < max(applied):
                raise MigrationError(
                    f"La version cible {target_version!r} est inférieure à la version "
                    f"déjà appliquée {max(applied)!r} ; utiliser downgrade()."
                )

        applied_now: list[str] = []
        for migration in self._migrations:
            if migration.version in applied:
                continue
            if target_version is not None and migration.version > target_version:
                break
            with transaction(self._connection):
                cursor = self._connection.cursor()
                try:
                    cursor.execute(migration.up_sql)
                    cursor.execute(
                        f"INSERT INTO {SCHEMA_MIGRATIONS_TABLE} "  # nosec B608 # identifiants fixes
                        "(version, name, checksum) "
                        "VALUES (%s, %s, %s)",
                        (migration.version, migration.name, migration.checksum),
                    )
                finally:
                    cursor.close()
            applied_now.append(migration.version)

        return tuple(applied_now)

    def downgrade(
        self,
        *,
        target_version: str | None = None,
        steps: int | None = None,
    ) -> tuple[str, ...]:
        """Annule des migrations appliquées dans l'ordre décroissant.

        Sans argument, annule uniquement la dernière migration appliquée
        (``steps=1``). Utiliser ``target_version="0000"`` pour revenir à un
        schéma vide.
        """
        if target_version is not None and steps is not None:
            raise MigrationError(
                "Spécifier soit 'target_version', soit 'steps', jamais les deux."
            )

        applied = self.verify_applied_checksums()
        applied_ordered = sorted(applied.keys(), reverse=True)

        if target_version is not None:
            if (
                not isinstance(target_version, str)
                or (
                    target_version != INITIAL_EMPTY_VERSION
                    and target_version not in self._by_version
                )
            ):
                raise MigrationError(
                    f"Version cible inconnue pour la descente : {target_version!r}."
                )
            if applied_ordered and target_version > applied_ordered[0]:
                raise MigrationError(
                    f"La version cible {target_version!r} est supérieure à la version "
                    f"courante {applied_ordered[0]!r}."
                )
            if not applied_ordered and target_version != INITIAL_EMPTY_VERSION:
                raise MigrationError(
                    f"Aucune migration appliquée : impossible de descendre vers {target_version!r}."
                )
            to_revert = [v for v in applied_ordered if v > target_version]
        else:
            effective_steps = 1 if steps is None else steps
            if type(effective_steps) is not int or effective_steps <= 0:
                raise MigrationError(
                    "Le paramètre 'steps' doit être un entier strictement positif."
                )
            to_revert = applied_ordered[:effective_steps]

        reverted: list[str] = []
        for version in to_revert:
            migration = self._by_version[version]
            with transaction(self._connection):
                cursor = self._connection.cursor()
                try:
                    cursor.execute(migration.down_sql)
                    cursor.execute(
                        f"DELETE FROM {SCHEMA_MIGRATIONS_TABLE} WHERE version = %s",  # nosec B608 # identifiants fixes
                        (version,),
                    )
                finally:
                    cursor.close()
            reverted.append(version)

        return tuple(reverted)
