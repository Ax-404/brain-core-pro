"""Essais unitaires du module ``brain_core.rejeu``."""

from __future__ import annotations

import unittest
from pathlib import Path

from brain_core.rejeu import (
    Cas,
    Scenario,
    exit_code,
    load_payloads,
    load_scenario,
    rejeu_cycle_journal,
)

ROOT = Path(__file__).resolve().parents[1]
ACCEPT = ROOT / "tests" / "acceptance" / "rejeu_j1a"


class TestRejeuUnit(unittest.TestCase):
    def test_load_scenario_et_payloads(self) -> None:
        scenario = load_scenario(ACCEPT / "scenarios" / "golden_launch.json")
        payloads = load_payloads(ACCEPT / "fixtures" / "golden_launch.json")
        if scenario is None or payloads is None:
            raise AssertionError("scenario ou payloads illisible")
        self.assertEqual(scenario.nom, "golden-launch")
        self.assertEqual(len(payloads), 2)

    def test_scenario_illisible(self) -> None:
        self.assertIsNone(load_scenario({"nom": "BAD", "cas": []}))
        self.assertIsNone(load_scenario({"nom": "ok", "cas": [{"id": "x", "attendu": "??"}]}))

    def test_payloads_non_liste(self) -> None:
        self.assertIsNone(load_payloads(ACCEPT / "scenarios" / "golden_launch.json"))

    def test_rejeu_inline_deterministe(self) -> None:
        payloads = (
            {
                "kind": "issue",
                "ts": "2026-12-09T12:00:00Z",
                "cycle": "cyc-unit",
                "repository": "owner/repo",
                "issue": 9,
                "decision": "launch",
                "reason": "first_launch",
                "launches_today": 1,
            },
        )
        scenario = Scenario("unit-launch", (Cas("issue-9", "launch"), Cas("contrat", "ok")))
        first = rejeu_cycle_journal(payloads, scenario)
        second = rejeu_cycle_journal(payloads, scenario)
        self.assertEqual(first.ecarts, ())
        self.assertEqual(first.empreinte, second.empreinte)
        self.assertEqual(exit_code(first), 0)

    def test_champ_hors_contrat_issue(self) -> None:
        payloads = (
            {
                "kind": "issue",
                "ts": "2026-12-09T12:00:00Z",
                "cycle": "cyc-unit",
                "repository": "owner/repo",
                "issue": 9,
                "decision": "launch",
                "reason": "first_launch",
                "extra": 1,
            },
        )
        scenario = Scenario("unit-extra", (Cas("contrat", "ok"),))
        verdict = rejeu_cycle_journal(payloads, scenario)
        self.assertIn("refus", verdict.ecarts)
        self.assertIn("contrat", verdict.ecarts)

    def test_lecture_ne_depend_pas_de_rejeu(self) -> None:
        source = (ROOT / "src" / "brain_core" / "commande.py").read_text(encoding="utf-8")
        self.assertNotIn("brain_core.rejeu", source)
        self.assertNotIn("from brain_core import rejeu", source)
