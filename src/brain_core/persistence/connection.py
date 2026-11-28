"""Configuration de connexion et protocole DB-API minimal pour PostgreSQL.

Aucun appel réseau n'est effectué à l'importation. La chaîne de connexion
(DSN) est lue à la demande depuis l'environnement et n'est jamais exposée en
clair dans les représentations d'objets.
"""

from __future__ import annotations

from collections.abc import Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
import os
from typing import Any, Protocol, runtime_checkable
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from brain_core.persistence.errors import ConfigurationError


DATABASE_URL_ENV = "BRAIN_CORE_DATABASE_URL"
SUPPORTED_DSN_SCHEMES = frozenset({"postgresql", "postgres"})
_SENSITIVE_QUERY_KEYS = frozenset({"password", "passfile", "sslpassword"})


def _validate_timeout(value: object) -> int:
    if type(value) is not int or value <= 0:
        raise ConfigurationError(
            "Le délai de connexion PostgreSQL doit être un entier strictement positif."
        )
    return value


def _validate_dsn(dsn: object) -> str:
    if not isinstance(dsn, str) or not dsn.strip():
        raise ConfigurationError(
            "La chaîne de connexion PostgreSQL doit être une chaîne non vide."
        )
    cleaned = dsn.strip()
    parsed = urlsplit(cleaned)
    if parsed.scheme.lower() not in SUPPORTED_DSN_SCHEMES:
        raise ConfigurationError(
            "Le schéma de connexion doit être 'postgresql' ou 'postgres'."
        )
    database_name = parsed.path.lstrip("/")
    if not database_name or "/" in database_name:
        raise ConfigurationError(
            "La chaîne de connexion PostgreSQL doit désigner une base dédiée valide."
        )
    query_params = dict(parse_qsl(parsed.query, keep_blank_values=True))
    host_param = query_params.get("host", "").strip()
    if not parsed.hostname and not host_param:
        raise ConfigurationError(
            "La chaîne de connexion PostgreSQL doit renseigner un hôte ou un socket local."
        )
    try:
        _ = parsed.port
    except ValueError as exc:
        raise ConfigurationError(
            "Le port de la chaîne de connexion PostgreSQL est invalide."
        ) from exc
    return cleaned


def redact_dsn(dsn: str) -> str:
    """Masque les identifiants éventuels d'une chaîne de connexion PostgreSQL."""
    parsed = urlsplit(dsn)
    netloc = parsed.netloc
    if "@" in netloc:
        userinfo, hostinfo = netloc.rsplit("@", 1)
        if ":" in userinfo:
            username = userinfo.split(":", 1)[0]
            redacted_userinfo = f"{username}:***" if username else "***"
        else:
            redacted_userinfo = userinfo
        netloc = f"{redacted_userinfo}@{hostinfo}"

    if parsed.query:
        sanitized_pairs = [
            (key, "***" if key.lower() in _SENSITIVE_QUERY_KEYS else value)
            for key, value in parse_qsl(parsed.query, keep_blank_values=True)
        ]
        query = urlencode(sanitized_pairs)
    else:
        query = ""

    return urlunsplit((parsed.scheme, netloc, parsed.path, query, ""))


@dataclass(frozen=True)
class DatabaseConfig:
    """Configuration validée d'accès à une base PostgreSQL dédiée."""

    dsn: str
    connect_timeout_seconds: int = 10

    def __post_init__(self) -> None:
        cleaned = _validate_dsn(self.dsn)
        object.__setattr__(self, "dsn", cleaned)
        _validate_timeout(self.connect_timeout_seconds)

    def redacted_dsn(self) -> str:
        """Retourne le DSN sans secret ni mot de passe."""
        return redact_dsn(self.dsn)

    def __repr__(self) -> str:
        return (
            f"DatabaseConfig(dsn={self.redacted_dsn()!r}, "
            f"connect_timeout_seconds={self.connect_timeout_seconds!r})"
        )

    @classmethod
    def from_env(
        cls,
        environ: Mapping[str, str] | None = None,
        *,
        env_var: str = DATABASE_URL_ENV,
        connect_timeout_seconds: int = 10,
    ) -> DatabaseConfig:
        """Construit la configuration en lisant la variable d'environnement."""
        if not isinstance(env_var, str) or not env_var.strip():
            raise ConfigurationError(
                "Le nom de variable d'environnement ne peut pas être vide."
            )
        source = os.environ if environ is None else environ
        raw_dsn = source.get(env_var)
        if raw_dsn is None or not raw_dsn.strip():
            raise ConfigurationError(
                f"Variable d'environnement {env_var!r} absente ou vide."
            )
        return cls(
            dsn=raw_dsn,
            connect_timeout_seconds=connect_timeout_seconds,
        )


@runtime_checkable
class CursorProtocol(Protocol):
    """Sous-ensemble DB-API 2.0 utilisé pour les requêtes paramétrées."""

    def execute(
        self,
        query: str,
        params: Sequence[Any] | None = None,
    ) -> Any:
        ...

    def fetchone(self) -> tuple[Any, ...] | None:
        ...

    def fetchall(self) -> list[tuple[Any, ...]]:
        ...

    def close(self) -> None:
        ...


@runtime_checkable
class ConnectionProtocol(Protocol):
    """Sous-ensemble DB-API 2.0 compatible avec psycopg et psycopg2."""

    def cursor(self) -> CursorProtocol:
        ...

    def commit(self) -> None:
        ...

    def rollback(self) -> None:
        ...

    def close(self) -> None:
        ...


@contextmanager
def transaction(connection: ConnectionProtocol) -> Iterator[ConnectionProtocol]:
    """Exécute un bloc dans une transaction avec commit ou rollback explicite.

    Si la connexion expose ``autocommit=True``, aucune clôture de transaction
    supplémentaire n'est envoyée.
    """
    autocommit = bool(getattr(connection, "autocommit", False))
    try:
        yield connection
    except Exception:
        if not autocommit:
            connection.rollback()
        raise
    else:
        if not autocommit:
            connection.commit()


def open_connection(
    config: DatabaseConfig,
    *,
    driver: Any = None,
) -> ConnectionProtocol:
    """Ouvre une connexion PostgreSQL à partir d'un pilote DB-API compatible.

    Aucun pilote n'est importé tant que cette fonction n'est pas appelée.
    """
    if not isinstance(config, DatabaseConfig):
        raise ConfigurationError(
            "Le paramètre 'config' doit être une instance de DatabaseConfig."
        )

    selected_driver = driver
    if selected_driver is None:
        for module_name in ("psycopg", "psycopg2"):
            try:
                selected_driver = __import__(module_name)
                break
            except ImportError:
                continue

    if selected_driver is None or not hasattr(selected_driver, "connect"):
        raise ConfigurationError(
            "Aucun pilote PostgreSQL compatible ('psycopg' ou 'psycopg2') n'est installé."
        )

    connection = selected_driver.connect(
        config.dsn,
        connect_timeout=config.connect_timeout_seconds,
    )
    if not isinstance(connection, ConnectionProtocol):
        raise ConfigurationError(
            "La connexion retournée par le pilote ne respecte pas ConnectionProtocol."
        )
    return connection
