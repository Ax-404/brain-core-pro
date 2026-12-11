"""Acceptation : dry-run de promouvoir.

Cinq conditions à 1 : pas d'exception, rien n'est écrit, le journal les porte à 1.
Une condition à 0 : sortie 2 après le journal qui montre ce 0, rien n'est écrit.
"""

from __future__ import annotations

import unittest
from unittest.mock import patch

from brain_core.commande import promote_main
from brain_core.environnement import ENV_VAR
from brain_core.persistence import load_migrations
from brain_core.promotion_gates import ORDER


_SHA = "a" * 40
_ECRITURE = frozenset(
    {"INSERT", "UPDATE", "DELETE", "ALTER", "DROP", "CREATE", "TRUNCATE"}
)


class _Curseur:
    def __init__(self, lien: _Lien) -> None:
        self._lien = lien
        self._lignes: list[tuple[object, ...]] = []

    def execute(self, query: str, params: object = None) -> None:
        head = query.lstrip().split(None, 1)[0].upper()
        if head in _ECRITURE:
            self._lien.writes += 1
        if "to_regclass" in query:
            nom = params[0] if isinstance(params, tuple) and params else ""
            present = nom == "schema_migrations" and self._lien.present
            self._lignes = [(nom,)] if present else [(None,)]
            return
        if "schema_migrations" in query:
            self._lignes = list(self._lien.rows)
            return
        self._lignes = []

    def fetchone(self) -> tuple[object, ...] | None:
        return self._lignes[0] if self._lignes else None

    def fetchall(self) -> list[tuple[object, ...]]:
        return list(self._lignes)

    def close(self) -> None:
        return None


class _Lien:
    def __init__(self, *, present: bool) -> None:
        self.present = present
        self.writes = 0
        self.rows: list[tuple[str, str]] = []
        if present:
            self.rows = [(item.version, item.checksum) for item in load_migrations()]

    def cursor(self) -> _Curseur:
        return _Curseur(self)

    def commit(self) -> None:
        self.writes += 1

    def rollback(self) -> None:
        return None

    def close(self) -> None:
        return None


class _Lecture:
    def __init__(self, failed: str) -> None:
        self._failed = failed

    def job(self, sha: str) -> str:
        return self._state("ci_green", sha)

    def verification(self, sha: str) -> str:
        return self._state("verification_ok", sha)

    def recette(self, sha: str) -> str:
        return self._state("recette_ok", sha)

    def _state(self, name: str, sha: str) -> str:
        if not sha or name == self._failed:
            return "failure"
        return "success"


def _summary(failed: str) -> dict[str, str]:
    if failed == "cycle_summary":
        return {"kind": "note"}
    return {"kind": "summary"}


class TestPromouvoirDryRun(unittest.TestCase):
    def test_cinq_conditions_a_un_sort_sans_ecrire(self) -> None:
        lien, ligne = self._sortie("")
        self.assertEqual(lien.writes, 0)
        self.assertIn("event=promouvoir", ligne)
        for name in ORDER:
            self.assertIn(f"{name}=1", ligne)

    def test_une_condition_a_zero_sort_deux_sans_ecrire(self) -> None:
        for name in ORDER:
            with self.subTest(name=name):
                lien, ligne = self._sortie(name)
                self.assertEqual(lien.writes, 0)
                self.assertIn(f"{name}=0", ligne)

    def _sortie(self, failed: str) -> tuple[_Lien, str]:
        lien = _Lien(present=failed != "migrations_listed")
        with patch("brain_core.contracts.gates.evaluate_deploy_gate") as deploys:
            with self.assertLogs("brain_core.commande", level="INFO") as captured:
                if failed:
                    with self.assertRaises(SystemExit) as caught:
                        self._promote(lien, failed)
                    self.assertEqual(caught.exception.code, 2)
                else:
                    self._promote(lien, failed)
            deploys.assert_not_called()
        ligne = next(item for item in captured.output if "event=promouvoir" in item)
        return lien, ligne

    def _promote(self, lien: _Lien, failed: str) -> None:
        promote_main(
            "exemple",
            "depot",
            environ={ENV_VAR: "prod"},
            connection=lien,
            installed=_SHA,
            lecture=_Lecture(failed),
            summary=_summary(failed),
            dry_run=True,
        )
