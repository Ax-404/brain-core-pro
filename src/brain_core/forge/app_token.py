"""Jeton d'installation d'une application, à la place du jeton personnel.

Les trois noms sont lus au moment de l'appel. Aucune valeur n'est écrite
dans le dépôt. Le jeton, le JWT et la clé ne sont pas journalisés.
"""

from __future__ import annotations

import logging
import os
import stat
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from threading import Lock

import jwt

from brain_core.forge.ports import ForgeError


GITHUB_APP_ID_ENV = "GITHUB_APP_ID"
GITHUB_APP_INSTALLATION_ID_ENV = "GITHUB_APP_INSTALLATION_ID"
GITHUB_APP_PRIVATE_KEY_PATH_ENV = "GITHUB_APP_PRIVATE_KEY_PATH"

_LOG = logging.getLogger("brain_core.forge.app_token")
_SKEW = timedelta(seconds=60)
_JWT_TTL = timedelta(minutes=9)
_RENEW_BEFORE = timedelta(minutes=3)
_EXCHANGE = "L'échange du jeton d'installation a échoué."
_UNREADABLE = "La clé privée de l'application est illisible."
_EXPOSED = "La clé privée de l'application est trop exposée."
_WARN = {
    "absent": "Configuration d'application absente, repli sur le jeton actuel.",
    "incomplete": "Configuration d'application incomplète, repli sur le jeton actuel.",
}


class AppTokenError(ForgeError):
    """Refus sans chemin, sans clé et sans jeton."""


@dataclass(frozen=True)
class _Settings:
    app_id: str
    installation_id: str
    private_key: str

    def __repr__(self) -> str:
        return "_Settings()"


def utc_now() -> datetime:
    """Instant UTC utilisé pour le JWT et le cache."""
    return datetime.now(timezone.utc)


class InstallationTokens:
    """Cache du jeton d'installation, renouvelé avant expiration."""

    def __init__(self) -> None:
        self._lock = Lock()
        self._warn_lock = Lock()
        self._cached = ""
        self._expires: datetime | None = None
        self._warned: set[str] = set()

    def bearer(self, env: Mapping[str, str], send: Callable[[str, str], object]) -> str:
        """Rend le jeton d'installation, ou une chaîne vide pour le repli."""
        now = utc_now()
        with self._lock:
            cached = self._fresh(now)
            if cached is not None:
                return cached
        try:
            kind, settings = _classify(env)
        except AppTokenError:
            kind, settings = ("incomplete", None)
        if settings is None:
            self._warn(kind)
            return ""
        with self._lock:
            cached = self._fresh(utc_now())
            if cached is not None:
                return cached
            token, expires = _mint(settings, send, now)
            self._cached = token
            self._expires = expires
            return token

    def _fresh(self, now: datetime) -> str | None:
        if self._cached == "" or self._expires is None:
            return None
        if now + _RENEW_BEFORE < self._expires:
            return self._cached
        return None

    def _warn(self, kind: str) -> None:
        with self._warn_lock:
            if kind in self._warned:
                return
            self._warned.add(kind)
        _LOG.warning("%s", _WARN[kind])


def installation_configured(env: Mapping[str, str]) -> bool:
    """Vrai si l'application est complète, sans ouvrir le réseau.

    Même classement que l'appel : trois variables non vides, identifiants
    acceptés, fichier de clé régulier et lisible, permissions au plus 0600.
    Une clé absente, illisible ou trop ouverte rend faux.
    """
    try:
        return _classify(env)[1] is not None
    except AppTokenError:
        return False


def _classify(env: Mapping[str, str]) -> tuple[str, _Settings | None]:
    app_id = _text(env.get(GITHUB_APP_ID_ENV))
    installation_id = _text(env.get(GITHUB_APP_INSTALLATION_ID_ENV))
    path = _text(env.get(GITHUB_APP_PRIVATE_KEY_PATH_ENV))
    if app_id is None and installation_id is None and path is None:
        return ("absent", None)
    if app_id is None or installation_id is None or path is None:
        return ("incomplete", None)
    if not _identifier(app_id) or not _identifier(installation_id):
        return ("incomplete", None)
    return ("ready", _Settings(app_id, installation_id, _load_key(path)))


def _text(raw: object) -> str | None:
    if not isinstance(raw, str):
        return None
    text = raw.strip()
    if text == "":
        return None
    return text


def _identifier(value: str) -> bool:
    return value.isdigit() and len(value) <= 12


def _load_key(path: str) -> str:
    try:
        descriptor = os.open(path, os.O_RDONLY)
    except OSError:
        raise AppTokenError(_UNREADABLE) from None
    owned = True
    try:
        _refuse_exposed(os.fstat(descriptor))
        handle = os.fdopen(descriptor, "r", encoding="utf-8")
        owned = False
        with handle:
            key = handle.read()
    except OSError:
        raise AppTokenError(_UNREADABLE) from None
    finally:
        if owned:
            os.close(descriptor)
    if "PRIVATE KEY" not in key:
        raise AppTokenError(_UNREADABLE)
    return key


def _refuse_exposed(info: os.stat_result) -> None:
    if not stat.S_ISREG(info.st_mode):
        raise AppTokenError(_UNREADABLE)
    if stat.S_IMODE(info.st_mode) & ~0o600:
        raise AppTokenError(_EXPOSED)


def _mint(
    settings: _Settings,
    send: Callable[[str, str], object],
    now: datetime,
) -> tuple[str, datetime]:
    signed = _sign(settings.app_id, settings.private_key, now)
    path = f"/app/installations/{settings.installation_id}/access_tokens"
    try:
        payload = send(path, signed)
    except (ForgeError, OSError):
        raise AppTokenError(_EXCHANGE) from None
    return _accepted(payload)


def _sign(app_id: str, private_key: str, now: datetime) -> str:
    issued = now - _SKEW
    claims = {
        "iat": int(issued.timestamp()),
        "exp": int((issued + _JWT_TTL).timestamp()),
        "iss": app_id,
    }
    try:
        encoded = jwt.encode(claims, private_key, algorithm="RS256")
    except jwt.PyJWTError:
        raise AppTokenError(_UNREADABLE) from None
    if not isinstance(encoded, str) or encoded.count(".") != 2:
        raise AppTokenError(_UNREADABLE)
    return encoded


def _accepted(payload: object) -> tuple[str, datetime]:
    if not isinstance(payload, dict):
        raise AppTokenError(_EXCHANGE)
    if type(payload.get("status")) is int:
        raise AppTokenError(_EXCHANGE)
    token = payload.get("token")
    if not isinstance(token, str) or token.strip() == "" or " " in token:
        raise AppTokenError(_EXCHANGE)
    return (token, _expiry(payload.get("expires_at")))


def _expiry(value: object) -> datetime:
    if not isinstance(value, str) or len(value) < 20 or len(value) > 40:
        raise AppTokenError(_EXCHANGE)
    text = value[:-1] + "+00:00" if value.endswith("Z") else value
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        raise AppTokenError(_EXCHANGE) from None
    if parsed.tzinfo is None:
        raise AppTokenError(_EXCHANGE)
    return parsed.astimezone(timezone.utc)
