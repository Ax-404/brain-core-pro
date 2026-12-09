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

    def test_kind_event_illisible(self) -> None:
        payloads = (
            {
                "kind": "event",
                "ts": "2026-12-09T12:00:00Z",
                "repository": "owner/repo",
                "decision": "comment",
                "reason": "forge_event",
                "event": "unit-evt-1",
                "issue": 8,
            },
        )
        scenario = Scenario("unit-event", (Cas("kind-inconnu", "illisible"),))
        verdict = rejeu_cycle_journal(payloads, scenario)
        self.assertIn("illisible", verdict.ecarts)
        self.assertEqual(dict(verdict.observations)["kind-inconnu"], "illisible")

    def test_retour_valide_et_negatifs(self) -> None:
        ok = (
            {
                "kind": "retour",
                "ts": "2026-12-09T12:00:00Z",
                "repository": "owner/repo",
                "decision": "reopen",
                "reason": "mesure",
                "event": "unit-retour-ok",
                "issue": 30,
                "sha": "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb",
            },
        )
        scenario = Scenario("unit-retour", (Cas("contrat", "ok"),))
        first = rejeu_cycle_journal(ok, scenario)
        second = rejeu_cycle_journal(ok, scenario)
        self.assertEqual(first.ecarts, ())
        self.assertEqual(first.empreinte, second.empreinte)

        bad_decision = ({**ok[0], "decision": "cancel"},)
        self.assertIn("refus", rejeu_cycle_journal(bad_decision, scenario).ecarts)

        bad_sha = ({**ok[0], "sha": "trop-court"},)
        self.assertIn("refus", rejeu_cycle_journal(bad_sha, scenario).ecarts)

    def test_summary_halt_cause_hors_motif(self) -> None:
        payloads = (
            {
                "kind": "summary",
                "ts": "2026-12-09T12:00:00Z",
                "cycle": "cyc-unit-halt",
                "repository": "owner/repo",
                "seen": 1,
                "launched": 0,
                "refused": 0,
                "waiting": 0,
                "halt_cause": "NOT_A_CODE",
            },
        )
        scenario = Scenario("unit-halt", (Cas("contrat", "ok"),))
        verdict = rejeu_cycle_journal(payloads, scenario)
        self.assertIn("refus", verdict.ecarts)
        self.assertEqual(dict(verdict.observations)["contrat"], "refus")

    def test_lecture_ne_depend_pas_de_rejeu(self) -> None:
        source = (ROOT / "src" / "brain_core" / "commande.py").read_text(encoding="utf-8")
        self.assertNotIn("brain_core.rejeu", source)
        self.assertNotIn("from brain_core import rejeu", source)
