"""Essais hors réseau du jeton d'installation. La clé est générée à la volée."""

from __future__ import annotations

import os
import tempfile
import threading
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

import jwt
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa

from brain_core.forge.app_token import (
    GITHUB_APP_ID_ENV,
    GITHUB_APP_INSTALLATION_ID_ENV,
    GITHUB_APP_PRIVATE_KEY_PATH_ENV,
    AppTokenError,
    InstallationTokens,
)
from brain_core.forge.github import GitHubForge, TransportRequest
from brain_core.statut import CONTEXT


APP = "4242"
INSTALLATION = "7171"
PERSONAL = "perso-factice-courant"
MINTED = "inst-factice-courant"
HIDDEN = "valeur-qui-ne-doit-pas-sortir"
SHA = "a" * 40
WHEN = datetime(2026, 12, 7, 10, 0, tzinfo=timezone.utc)
_EXCHANGE = "L'échange du jeton d'installation a échoué."


def _pair() -> tuple[bytes, object]:
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    private = key.private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.PKCS8,
        encryption_algorithm=serialization.NoEncryption(),
    )
    return private, key.public_key()


def _write_key(directory: Path, mode: int, private: bytes) -> Path:
    path = directory / "cle.pem"
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, mode)
    try:
        os.write(descriptor, private)
    finally:
        os.close(descriptor)
    return path


def _stamp(moment: datetime) -> str:
    return moment.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


class _Script:
    def __init__(self, answers: list[object]) -> None:
        self.answers = list(answers)
        self.calls: list[TransportRequest] = []

    def __call__(self, request: TransportRequest) -> object:
        self.calls.append(request)
        if not self.answers:
            return {"status": 500, "body": HIDDEN}
        return self.answers.pop(0)


class TestInstallationToken(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.private, cls.public = _pair()

    def setUp(self) -> None:
        self._directory = tempfile.TemporaryDirectory()
        self.addCleanup(self._directory.cleanup)
        self.root = Path(self._directory.name)

    def test_exchange_is_cached_and_reads_use_the_installation_token(self) -> None:
        path = _write_key(self.root, 0o600, self.private)
        expires = WHEN + timedelta(minutes=10)
        script = _Script([
            {"token": MINTED, "expires_at": _stamp(expires)},
            {"state": "success", "context": CONTEXT},
            [],
            {"state": "failure", "context": CONTEXT},
        ])
        forge = self._forge(script, self._env(path))
        with (
            patch("brain_core.forge.app_token.utc_now", return_value=WHEN),
            self.assertNoLogs("brain_core.forge.app_token", level="INFO"),
        ):
            posted = forge.put_status(SHA, "success")
            self.assertIsNone(forge.current_status(SHA))
            again = forge.put_status(SHA, "failure")
        self.assertEqual(posted, "ok")
        self.assertEqual(again, "ok")
        exchanges = [call for call in script.calls if call.path.endswith("/access_tokens")]
        self.assertEqual(len(exchanges), 1)
        self.assertEqual(exchanges[0].method, "POST")
        self.assertEqual(exchanges[0].path, f"/app/installations/{INSTALLATION}/access_tokens")
        signed = exchanges[0].headers["Authorization"].removeprefix("Bearer ")
        self._assert_jwt(signed)
        bearers = [call.headers["Authorization"] for call in script.calls]
        self.assertEqual(bearers[1:], [f"Bearer {MINTED}"] * 3)
        self.assertNotIn(f"Bearer {PERSONAL}", bearers)
        self.assertNotIn(PERSONAL, repr(forge))
        self.assertNotIn(MINTED, repr(exchanges[0]))

    def test_token_is_renewed_before_expiration(self) -> None:
        path = _write_key(self.root, 0o400, self.private)
        moments = {"now": WHEN}
        script = _Script([
            {"token": MINTED, "expires_at": _stamp(WHEN + timedelta(minutes=10))},
            {"state": "success", "context": CONTEXT},
            {"state": "success", "context": CONTEXT},
            {"token": MINTED, "expires_at": _stamp(WHEN + timedelta(minutes=20))},
            {"state": "success", "context": CONTEXT},
        ])
        forge = self._forge(script, self._env(path))

        def clock() -> datetime:
            return moments["now"]

        with patch("brain_core.forge.app_token.utc_now", side_effect=clock):
            forge.put_status(SHA, "success")
            moments["now"] = WHEN + timedelta(minutes=6)
            forge.put_status(SHA, "success")
            moments["now"] = WHEN + timedelta(minutes=8)
            forge.put_status(SHA, "success")
        exchanges = [call for call in script.calls if call.path.endswith("/access_tokens")]
        self.assertEqual(len(exchanges), 2)

    def test_crossing_calls_exchange_once(self) -> None:
        path = _write_key(self.root, 0o600, self.private)
        gate = threading.Event()
        ready = threading.Barrier(2)
        script = _Script([
            {"token": MINTED, "expires_at": _stamp(WHEN + timedelta(hours=1))},
            {"state": "success", "context": CONTEXT},
            {"state": "success", "context": CONTEXT},
        ])

        def transport(request: TransportRequest) -> object:
            if request.path.endswith("/access_tokens"):
                gate.wait(timeout=1)
            return script(request)

        forge = GitHubForge(
            owner="example.invalid",
            repo="projet",
            transport=transport,
            token=PERSONAL,
            environ=self._env(path),
        )
        found: list[str] = []
        guard = threading.Lock()

        def worker() -> None:
            ready.wait()
            result = forge.put_status(SHA, "success")
            with guard:
                found.append(result)

        first = threading.Thread(target=worker)
        second = threading.Thread(target=worker)
        with patch("brain_core.forge.app_token.utc_now", return_value=WHEN):
            first.start()
            second.start()
            gate.set()
            first.join()
            second.join()
        exchanges = [call for call in script.calls if call.path.endswith("/access_tokens")]
        self.assertEqual(len(exchanges), 1)
        self.assertEqual(sorted(found), ["ok", "ok"])

    def test_absent_or_incomplete_config_falls_back_without_secrets(self) -> None:
        script = _Script([[], []])
        absent = self._forge(script, {"GITHUB_TOKEN": PERSONAL})
        with self.assertLogs("brain_core.forge.app_token", level="WARNING") as captured:
            self.assertIsNone(absent.current_status(SHA))
            self.assertIsNone(absent.current_status(SHA))
        self.assertEqual(len(captured.output), 1)
        self.assertIn("absente", captured.output[0])
        self.assertNotIn(PERSONAL, " ".join(captured.output))
        self.assertEqual(script.calls[0].headers["Authorization"], f"Bearer {PERSONAL}")
        self.assertTrue(all(not call.path.endswith("/access_tokens") for call in script.calls))
        partial = _Script([[]])
        forge = self._forge(partial, {GITHUB_APP_ID_ENV: "918273", "GITHUB_TOKEN": PERSONAL})
        with self.assertLogs("brain_core.forge.app_token", level="WARNING") as captured:
            self.assertIsNone(forge.current_status(SHA))
        text = " ".join(captured.output)
        self.assertIn("incomplète", text)
        self.assertNotIn("918273", text)
        self.assertNotIn(PERSONAL, text)
        self.assertEqual(partial.calls[0].headers["Authorization"], f"Bearer {PERSONAL}")

    def test_exchange_errors_do_not_fall_back_or_cache(self) -> None:
        path = _write_key(self.root, 0o600, self.private)
        secret = f"{HIDDEN} {MINTED} {PERSONAL}"
        for code in (401, 403, 500, 502):
            with self.subTest(code=code):
                script = _Script([
                    {"status": code, "body": secret},
                    {"status": code, "body": secret},
                ])
                forge = self._forge(script, self._env(path))
                with (
                    patch("brain_core.forge.app_token.utc_now", return_value=WHEN),
                    self.assertNoLogs("brain_core.forge.app_token", level="WARNING"),
                ):
                    first = forge.put_status(SHA, "success")
                    second = forge.put_status(SHA, "success")
                self.assertEqual(first, "unavailable")
                self.assertEqual(second, "unavailable")
                self.assertEqual(len(script.calls), 2)
                self.assertTrue(all(call.path.endswith("/access_tokens") for call in script.calls))
                self.assertNotIn(PERSONAL, " ".join(call.headers["Authorization"] for call in script.calls))
                with self.assertRaises(AppTokenError) as caught:
                    InstallationTokens().bearer(
                        self._env(path),
                        lambda _path, _signed: {"status": code, "body": secret},
                    )
                self.assertEqual(str(caught.exception), _EXCHANGE)
                self.assertNotIn(secret, str(caught.exception))
                self.assertNotIn(str(path), str(caught.exception))

    def test_unreadable_or_wide_key_uses_the_current_token(self) -> None:
        missing = self.root / "absente.pem"
        self._assert_current_token(missing)
        wide = _write_key(self.root, 0o600, self.private)
        for mode in (0o644, 0o640, 0o604, 0o666, 0o700):
            with self.subTest(mode=oct(mode)):
                os.chmod(wide, mode)
                self._assert_current_token(wide)

    def _assert_current_token(self, path: Path) -> None:
        script = _Script([[]])
        forge = self._forge(script, self._env(path))
        with self.assertLogs("brain_core.forge.app_token", level="WARNING") as captured:
            self.assertEqual(forge.list_issues(), [])
        self.assertEqual(len(script.calls), 1)
        self.assertFalse(script.calls[0].path.endswith("/access_tokens"))
        self.assertEqual(script.calls[0].headers["Authorization"], f"Bearer {PERSONAL}")
        text = " ".join(captured.output)
        self.assertNotIn(str(path), text)
        self.assertNotIn(PERSONAL, text)
        self.assertNotIn(self.private.decode("utf-8"), text)
        self.assertNotIn("PRIVATE", text)

    def _assert_jwt(self, signed: str) -> None:
        header = jwt.get_unverified_header(signed)
        claims = jwt.decode(
            signed,
            self.public,
            algorithms=["RS256"],
            options={"verify_exp": False, "verify_iat": False},
        )
        now = int(WHEN.timestamp())
        self.assertEqual(header["alg"], "RS256")
        self.assertEqual(claims["iss"], APP)
        self.assertLessEqual(claims["iat"], now - 30)
        self.assertGreaterEqual(claims["iat"], now - 120)
        self.assertLessEqual(claims["exp"] - claims["iat"], 600)
        self.assertGreater(claims["exp"], now)

    def _env(self, path: Path) -> dict[str, str]:
        return {
            GITHUB_APP_ID_ENV: APP,
            GITHUB_APP_INSTALLATION_ID_ENV: INSTALLATION,
            GITHUB_APP_PRIVATE_KEY_PATH_ENV: str(path),
            "GITHUB_TOKEN": PERSONAL,
        }

    def _forge(self, script: _Script, env: dict[str, str]) -> GitHubForge:
        return GitHubForge(
            owner="example.invalid",
            repo="projet",
            transport=script,
            token=PERSONAL,
            environ=env,
        )
