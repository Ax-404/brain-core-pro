"""Reconnexion PostgreSQL bornée pour la boucle de lecture.

Sur coupure, la connexion est fermée puis rouverte avec un backoff fixe.
Aucun secret ni DSN n'est journalisé. Les constantes suffisent : aucune
variable d'environnement nouvelle n'est exigée.
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Mapping, Sequence
from datetime import timedelta

from brain_core.persistence.connection import (
    DATABASE_URL_ENV,
    ConnectionProtocol,
    CursorProtocol,
    DatabaseConfig,
    open_connection,
)
from brain_core.persistence.errors import ConfigurationError, PersistenceError

_LOG = logging.getLogger("brain_core.garde")

RECONNECT_BACKOFF_SECONDS: tuple[int, ...] = (1, 2, 5, 10, 30)
RECONNECT_MAX_FAILURES = 5

_CONNECTION_NAMES = frozenset({"OperationalError", "InterfaceError"})
_BASE_TYPES = frozenset({BaseException, Exception, object})


class SwappableConnection:
    """Connexion DB-API dont l'implémentation peut être remplacée après coupure."""

    def __init__(self, inner: ConnectionProtocol) -> None:
        if not isinstance(inner, ConnectionProtocol):
            raise ConfigurationError(
                "La connexion fournie doit respecter ConnectionProtocol."
            )
        self._inner = inner

    def swap(self, inner: ConnectionProtocol) -> None:
        if not isinstance(inner, ConnectionProtocol):
            raise ConfigurationError(
                "La connexion fournie doit respecter ConnectionProtocol."
            )
        self._inner = inner

    def underlying(self) -> ConnectionProtocol:
        """Connexion réelle sous le support."""
        return self._inner

    def cursor(self) -> CursorProtocol:
        return self._inner.cursor()

    def commit(self) -> None:
        self._inner.commit()

    def rollback(self) -> None:
        self._inner.rollback()

    def close(self) -> None:
        self._inner.close()

    @property
    def autocommit(self) -> bool:
        return bool(getattr(self._inner, "autocommit", False))


def is_connection_error(exc: BaseException) -> bool:
    """Vrai pour OperationalError ou InterfaceError d'un pilote psycopg."""
    types = _driver_error_types()
    current: BaseException | None = exc
    seen: set[int] = set()
    while current is not None and id(current) not in seen:
        seen.add(id(current))
        if types and isinstance(current, types):
            return True
        if _matches_driver_hierarchy(current):
            return True
        current = current.__cause__
    return False


def close_quietly(connection: ConnectionProtocol | None) -> None:
    """Ferme sans masquer une autre erreur en cours."""
    if connection is None:
        return
    try:
        connection.close()
    except Exception:
        return


def backoff_delay(failures: int, schedule: Sequence[int] = RECONNECT_BACKOFF_SECONDS) -> timedelta:
    """Délai borné pour le Nième échec consécutif (1-indexé)."""
    if failures < 1:
        raise PersistenceError("Le compteur de reconnexion est invalide.")
    if not schedule:
        raise PersistenceError("Le calendrier de reconnexion est vide.")
    index = min(failures, len(schedule)) - 1
    seconds = schedule[index]
    if type(seconds) is not int or seconds < 0:
        raise PersistenceError("Le calendrier de reconnexion est invalide.")
    return timedelta(seconds=seconds)


def log_reconnexion(*, attempt: int, max_attempts: int = RECONNECT_MAX_FAILURES) -> None:
    """Journal garde sans secret ni DSN."""
    _LOG.warning(
        "event=reconnexion attempt=%s max_attempts=%s",
        attempt,
        max_attempts,
    )


def reopen(
    config: DatabaseConfig,
    *,
    holder: SwappableConnection | None = None,
    driver: object | None = None,
) -> ConnectionProtocol:
    """Ouvre une connexion et la place dans le support s'il est fourni."""
    opened = open_connection(config, driver=driver)
    if holder is not None:
        holder.swap(opened)
        return holder
    return opened


def recover(
    *,
    holder: SwappableConnection,
    environ: Mapping[str, str],
    failures: int,
    sleeper: Callable[[timedelta], None],
    schedule: Sequence[int] = RECONNECT_BACKOFF_SECONDS,
    max_failures: int = RECONNECT_MAX_FAILURES,
    opener: Callable[..., ConnectionProtocol] | None = None,
) -> int:
    """Ferme, attend, rouvre. Rend le compteur atteint ou lève SystemExit."""
    if failures < 1:
        raise PersistenceError("Le compteur de reconnexion est invalide.")
    current = failures
    while True:
        if current > max_failures:
            raise SystemExit(1)
        log_reconnexion(attempt=current, max_attempts=max_failures)
        close_quietly(holder)
        sleeper(backoff_delay(current, schedule))
        raw = environ.get(DATABASE_URL_ENV)
        if not isinstance(raw, str) or not raw.strip():
            raise SystemExit(1)
        try:
            config = DatabaseConfig.from_env(environ)
        except ConfigurationError:
            raise SystemExit(1) from None
        try:
            if opener is None:
                reopen(config, holder=holder)
            else:
                opened = opener(config)
                if not isinstance(opened, ConnectionProtocol):
                    raise ConfigurationError(
                        "La connexion retournée ne respecte pas ConnectionProtocol."
                    )
                holder.swap(opened)
            return current
        except SystemExit:
            raise
        except Exception:
            current += 1


def _driver_error_types() -> tuple[type[BaseException], ...]:
    found: list[type[BaseException]] = []
    for module_name in ("psycopg", "psycopg2"):
        try:
            module = __import__(module_name)
        except ImportError:
            continue
        for attr in ("OperationalError", "InterfaceError"):
            candidate = getattr(module, attr, None)
            if isinstance(candidate, type) and issubclass(candidate, BaseException):
                found.append(candidate)
    return tuple(found)


def _matches_driver_hierarchy(exc: BaseException) -> bool:
    """Reconnaît la hiérarchie psycopg sans élargir aux erreurs métier."""
    for cls in type(exc).mro():
        if cls in _BASE_TYPES:
            continue
        if cls.__name__ not in _CONNECTION_NAMES:
            continue
        module = getattr(cls, "__module__", "")
        if not isinstance(module, str):
            continue
        if module == "psycopg" or module.startswith("psycopg.") or module.startswith("psycopg2"):
            return True
    return False
