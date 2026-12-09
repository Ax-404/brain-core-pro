"""Acceptation J1b : kind event, retour et halt_cause (mission rejeu_j1b)."""

from __future__ import annotations

import unittest
from pathlib import Path

from brain_core.rejeu import exit_code, load_payloads, load_scenario, rejeu_cycle_journal

ROOT = Path(__file__).resolve().parent
FIXTURES = ROOT / "fixtures"
SCENARIOS = ROOT / "scenarios"
NEGATIF = "contrat_negatif.json"
MARKS = ("token", "dsn", "password", "ghp_", "http://", "https://")


def _pair(fixture: str, scenario: str) -> tuple[object, object]:
    payloads = load_payloads(FIXTURES / fixture)
    loaded = load_scenario(SCENARIOS / scenario)
    if payloads is None or loaded is None:
        raise AssertionError("fixture ou scenario illisible")
    return payloads, loaded


class TestRejeuJ1bAcceptance(unittest.TestCase):
    def test_kind_event_illisible(self) -> None:
        payloads, scenario = _pair("kind_event.json", "kind_event.json")
        verdict = rejeu_cycle_journal(payloads, scenario)
        self.assertEqual(verdict.ecarts, ("illisible",))
        self.assertEqual(exit_code(verdict), 1)
        self.assertEqual(dict(verdict.observations)["kind-inconnu"], "illisible")

    def test_retour_valide_deterministe(self) -> None:
        payloads, scenario = _pair("retour_valide.json", "retour_valide.json")
        first = rejeu_cycle_journal(payloads, scenario)
        second = rejeu_cycle_journal(payloads, scenario)
        self.assertEqual(first.ecarts, ())
        self.assertEqual(exit_code(first), 0)
        self.assertEqual(dict(first.observations)["contrat"], "ok")
        self.assertEqual(first.empreinte, second.empreinte)
        self.assertEqual(first.observations, second.observations)

    def test_retour_decision_hors_ensemble(self) -> None:
        self._refus("retour_decision_hors_ensemble.json")

    def test_retour_sha_longueur_invalide(self) -> None:
        self._refus("retour_sha_longueur_invalide.json")

    def test_summary_halt_cause_hors_motif(self) -> None:
        self._refus("summary_halt_cause_hors_motif.json")

    def test_fixtures_sans_secret(self) -> None:
        for path in sorted(FIXTURES.glob("*.json")):
            text = path.read_text(encoding="utf-8").casefold()
            for mark in MARKS:
                self.assertNotIn(mark, text, msg=path.name)

    def _refus(self, fixture: str) -> None:
        payloads, scenario = _pair(fixture, NEGATIF)
        verdict = rejeu_cycle_journal(payloads, scenario)
        self.assertEqual(verdict.ecarts, ("refus",))
        self.assertEqual(exit_code(verdict), 1)
        self.assertEqual(dict(verdict.observations)["contrat"], "refus")
