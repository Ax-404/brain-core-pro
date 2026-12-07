"""Démarrage de brain-lecture, par la console installée. Aucun appel réseau."""

from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa

from brain_core import commande
from brain_core.contracts import STOP_LABEL
from brain_core.forge.app_token import (
    GITHUB_APP_ID_ENV,
    GITHUB_APP_INSTALLATION_ID_ENV,
    GITHUB_APP_PRIVATE_KEY_PATH_ENV,
)
from brain_core.forge.github import GITHUB_TOKEN_ENV_VAR, TransportRequest


OWNER = "alpha"
REPOSITORY = "beta"
_APP = "1"
_INSTALLATION = "2"
_TOKEN = "jeton-factice"  # nosec B105 # valeur factice
_MINTED = "inst-factice"  # nosec B105 # valeur factice
_EXPIRES = "2026-12-07T12:00:00Z"


def _no_sleep(_delay: object) -> None:
    raise AssertionError("attente")


def _no_network(_request: object) -> object:
    raise AssertionError("reseau")


def _pair() -> bytes:
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    return key.private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.PKCS8,
        encryption_algorithm=serialization.NoEncryption(),
    )


def _write_key(directory: Path, name: str, mode: int, private: bytes) -> Path:
    path = directory / name
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        os.write(descriptor, private)
    finally:
        os.close(descriptor)
    os.chmod(path, mode)
    return path


def _issue() -> dict[str, object]:
    return {
        "number": 4,
        "title": "Arret",
        "body": "Texte public.",
        "user": {"login": "lecteur"},
        "state": "open",
        "labels": [{"name": STOP_LABEL}],
    }


class _Provider:
    """Transport factice. Il n'ouvre aucune connexion."""

    def __init__(self) -> None:
        self.calls: list[TransportRequest] = []

    def __call__(self, request: TransportRequest) -> object:
        self.calls.append(request)
        if request.method == "POST" and request.path.endswith("/access_tokens"):
            return {"token": _MINTED, "expires_at": _EXPIRES}
        issue = _issue()
        if request.path.endswith("/issues"):
            return [issue]
        if "/issues/" in request.path:
            return issue
        raise AssertionError(request.method)


class TestLectureStartup(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.private = _pair()

    def setUp(self) -> None:
        self._directory = tempfile.TemporaryDirectory()
        self.addCleanup(self._directory.cleanup)
        self.root = Path(self._directory.name)

    def test_complete_app_starts_without_a_token(self) -> None:
        for mode in (0o600, 0o400):
            with self.subTest(mode=oct(mode)):
                path = _write_key(self.root, f"mode-{mode:o}", mode, self.private)
                calls = self._start(self._app(path))
                self.assertTrue(any(call.path.endswith("/access_tokens") for call in calls))
                self.assertTrue(any(call.path.endswith("/issues") for call in calls))
                self.assertNotIn(_TOKEN, self._bearers(calls))

    def test_incomplete_app_exits_before_any_call(self) -> None:
        ready = _write_key(self.root, "ferme", 0o600, self.private)
        opened = _write_key(self.root, "ouverte", 0o644, self.private)
        group = _write_key(self.root, "groupe", 0o660, self.private)
        execute = _write_key(self.root, "execution", 0o700, self.private)
        closed = _write_key(self.root, "nulle", 0o000, self.private)
        target = _write_key(self.root, "cible", 0o644, self.private)
        cases = {
            "variable absente": self._drop(self._app(ready), GITHUB_APP_ID_ENV),
            "variable vide": self._blank(self._app(ready), GITHUB_APP_INSTALLATION_ID_ENV, ""),
            "variable blanche": self._blank(self._app(ready), GITHUB_APP_PRIVATE_KEY_PATH_ENV, "  "),
            "cle absente": self._app(self.root / "absente"),
            "cle illisible": self._app(self.root),
            "cle ouverte": self._app(opened),
            "mode 0660": self._app(group),
            "mode 0700": self._app(execute),
            "mode 000": self._app(closed),
            "lien ouvert": self._app(self._link(target)),
        }
        for name, env in cases.items():
            with self.subTest(name=name):
                self.assertEqual(self._refuse(env), [])

    def test_token_alone_starts(self) -> None:
        env = {"BRAIN_PROJECT_ENV": "prod", GITHUB_TOKEN_ENV_VAR: _TOKEN}
        calls = self._start(env)
        self.assertTrue(calls)
        self.assertTrue(all(not call.path.endswith("/access_tokens") for call in calls))
        self.assertIn(f"Bearer {_TOKEN}", self._bearers(calls))

    def test_nothing_exits_before_any_call(self) -> None:
        self.assertEqual(self._refuse({"BRAIN_PROJECT_ENV": "prod"}), [])

    def test_incomplete_app_with_a_token_still_starts(self) -> None:
        ready = _write_key(self.root, "repli", 0o600, self.private)
        missing = self._drop(self._app(ready), GITHUB_APP_INSTALLATION_ID_ENV)
        missing[GITHUB_TOKEN_ENV_VAR] = _TOKEN
        calls = self._start(missing)
        self._assert_uses_token(calls)
        opened = _write_key(self.root, "repli-ouverte", 0o644, self.private)
        group = _write_key(self.root, "repli-groupe", 0o660, self.private)
        execute = _write_key(self.root, "repli-execution", 0o700, self.private)
        closed = _write_key(self.root, "repli-nulle", 0o000, self.private)
        target = _write_key(self.root, "repli-cible", 0o644, self.private)
        paths = (
            opened,
            group,
            execute,
            closed,
            self._link(target),
            self.root / "repli-absente",
            self.root,
        )
        for path in paths:
            with self.subTest(path=path.name):
                env = self._app(path)
                env[GITHUB_TOKEN_ENV_VAR] = _TOKEN
                with self.assertLogs("brain_core.forge.app_token", level="WARNING") as captured:
                    used = self._start(env)
                self._assert_uses_token(used)
                text = " ".join(captured.output)
                self.assertNotIn("PRIVATE", text)
                self.assertNotIn(_TOKEN, text)
                self.assertNotIn(path.name, text)

    def _start(self, env: dict[str, str]) -> list[TransportRequest]:
        provider = _Provider()
        with _Guard(provider):
            commande.console(environ=env)
        return provider.calls

    def _refuse(self, env: dict[str, str]) -> list[TransportRequest]:
        provider = _Provider()
        with _Guard(provider):
            with self.assertRaises(SystemExit) as caught:
                commande.console(environ=env)
        self.assertEqual(caught.exception.code, 2)
        return provider.calls

    def _app(self, path: Path) -> dict[str, str]:
        return {
            "BRAIN_PROJECT_ENV": "prod",
            GITHUB_APP_ID_ENV: _APP,
            GITHUB_APP_INSTALLATION_ID_ENV: _INSTALLATION,
            GITHUB_APP_PRIVATE_KEY_PATH_ENV: str(path),
        }

    @staticmethod
    def _drop(env: dict[str, str], key: str) -> dict[str, str]:
        copied = dict(env)
        copied.pop(key)
        return copied

    @staticmethod
    def _blank(env: dict[str, str], key: str, value: str) -> dict[str, str]:
        copied = dict(env)
        copied[key] = value
        return copied

    def _link(self, target: Path) -> Path:
        path = self.root / f"lien-{target.name}"
        path.symlink_to(target)
        return path

    def _assert_uses_token(self, calls: list[TransportRequest]) -> None:
        self.assertTrue(calls)
        self.assertTrue(all(not call.path.endswith("/access_tokens") for call in calls))
        self.assertIn(f"Bearer {_TOKEN}", self._bearers(calls))

    @staticmethod
    def _bearers(calls: list[TransportRequest]) -> list[str]:
        return [call.headers.get("Authorization", "") for call in calls]


class _Guard:
    """Branche la console sur un faux transport et interdit le réseau."""

    def __init__(self, provider: _Provider) -> None:
        self._provider = provider
        self._stack: list[object] = []

    def __enter__(self) -> _Provider:
        self._stack = [
            patch("brain_core.commande.github_http_transport", self._provider),
            patch("brain_core.commande.sleep_for", _no_sleep),
            patch("urllib.request.urlopen", _no_network),
            patch.object(commande.sys, "argv", ["brain-lecture", OWNER, REPOSITORY]),
        ]
        for item in self._stack:
            item.__enter__()
        return self._provider

    def __exit__(self, exc_type: object, exc: object, tb: object) -> bool:
        failed = False
        for item in reversed(self._stack):
            closer = getattr(item, "__exit__")
            if closer(exc_type, exc, tb):
                failed = True
        return failed
