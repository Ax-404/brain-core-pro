"""Garde-fou du dépôt cible, avant tout appel de forge."""

from __future__ import annotations

import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

from brain_core.commande import main
from brain_core.contracts import STOP_LABEL
from brain_core.depot import ALLOWED_REPOSITORIES_ENV, repository_refusal
from brain_core.environnement import ENV_VAR
from brain_core.forge.app_token import (
    GITHUB_APP_ID_ENV,
    GITHUB_APP_INSTALLATION_ID_ENV,
    GITHUB_APP_PRIVATE_KEY_PATH_ENV,
)
from brain_core.forge.ports import ForgeIssue


OWNER = "alpha"
REPOSITORY = "beta"
TARGET = "alpha/beta"
HIDDEN = "gamma/delta"
BROKEN = "porte-jeton"


def _stop() -> ForgeIssue:
    return ForgeIssue(
        number=4,
        title="Arret",
        body="Texte public.",
        author="lecteur",
        state="open",
        labels=(STOP_LABEL,),
    )


class _Forge:
    def __init__(self) -> None:
        self.calls: list[str] = []

    def list_issues(self, *, state: str = "open", labels: object = None) -> list[ForgeIssue]:
        del labels
        self.calls.append("list")
        return [issue for issue in (_stop(),) if issue.state == state]

    def get_issue(self, number: int) -> ForgeIssue:
        del number
        self.calls.append("get")
        return _stop()


class TestRepositoryGuard(unittest.TestCase):
    def test_a_listed_repository_starts(self) -> None:
        forge = _Forge()
        with self.assertNoLogs("brain_core.depot", level="WARNING"):
            main(
                forge,
                owner=OWNER,
                repository=REPOSITORY,
                environ={ENV_VAR: "staging", ALLOWED_REPOSITORIES_ENV: f"{TARGET}, {HIDDEN}"},
                sleep=self._fail_sleep,
                clock=self._clock,
            )
        self.assertEqual(forge.calls, ["list", "get"])

    def test_default_staging_also_accepts_the_list(self) -> None:
        self.assertIsNone(repository_refusal({ALLOWED_REPOSITORIES_ENV: TARGET}, OWNER, REPOSITORY))

    def test_outside_absent_and_malformed_stop_before_the_forge(self) -> None:
        cases = (
            ("refused", {ENV_VAR: "staging", ALLOWED_REPOSITORIES_ENV: HIDDEN}, HIDDEN),
            ("absent", {ENV_VAR: "staging"}, OWNER),
            ("empty", {ENV_VAR: "staging", ALLOWED_REPOSITORIES_ENV: "   "}, "   "),
            ("malformed", {ENV_VAR: "staging", ALLOWED_REPOSITORIES_ENV: BROKEN}, BROKEN),
        )
        for reason, environ, hidden in cases:
            with self.subTest(reason=reason):
                forge = _Forge()
                with self.assertLogs("brain_core.depot", level="WARNING") as captured:
                    with patch("brain_core.commande.resolve_forge", side_effect=AssertionError("forge")):
                        with self.assertRaises(SystemExit) as caught:
                            main(forge, owner=OWNER, repository=REPOSITORY, environ=environ)
                self.assertEqual(caught.exception.code, 2)
                self.assertEqual(forge.calls, [])
                text = " ".join(captured.output)
                self.assertIn(f"reason={reason}", text)
                self.assertNotIn(hidden, text)
                self.assertNotIn(OWNER, text)
                self.assertNotIn(REPOSITORY, text)
                self.assertNotIn(TARGET, text)

    def test_prod_ignores_the_list(self) -> None:
        for values in ({}, {ALLOWED_REPOSITORIES_ENV: BROKEN}, {ALLOWED_REPOSITORIES_ENV: ""}):
            with self.subTest(values=tuple(values)):
                forge = _Forge()
                environ = {ENV_VAR: "prod", **values}
                with self.assertNoLogs("brain_core.depot", level="WARNING"):
                    main(
                        forge,
                        owner=OWNER,
                        repository=REPOSITORY,
                        environ=environ,
                        sleep=self._fail_sleep,
                        clock=self._clock,
                    )
                self.assertEqual(forge.calls, ["list", "get"])
                self.assertIsNone(repository_refusal(environ, OWNER, REPOSITORY))

    def test_app_installation_names_stay_unchanged(self) -> None:
        self.assertEqual(
            (GITHUB_APP_ID_ENV, GITHUB_APP_INSTALLATION_ID_ENV, GITHUB_APP_PRIVATE_KEY_PATH_ENV),
            ("GITHUB_APP_ID", "GITHUB_APP_INSTALLATION_ID", "GITHUB_APP_PRIVATE_KEY_PATH"),
        )

    @staticmethod
    def _fail_sleep(_delay: timedelta) -> None:
        raise AssertionError("attente")

    @staticmethod
    def _clock() -> datetime:
        return datetime(2026, 1, 1, tzinfo=timezone.utc)
