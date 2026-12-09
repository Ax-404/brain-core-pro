"""Acceptation J1a : harnais de rejeu ``cycle_journal`` (mission rejeu_j1a)."""

from __future__ import annotations

import unittest
from pathlib import Path

from brain_core.mesures_paliers import load_seuils
from brain_core.rejeu import (
    exit_code,
    load_payloads,
    load_scenario,
    rejeu_cycle_journal,
)

ROOT = Path(__file__).resolve().parent
FIXTURES = ROOT / "fixtures"
SCENARIOS = ROOT / "scenarios"
POLICY = ROOT.parents[2] / "docs" / "politique-autonomie.yml"
POLICY_PKG = ROOT.parents[2] / "src" / "brain_core" / "politique-autonomie.yml"


def _load_pair(name: str) -> tuple[object, object]:
    payloads = load_payloads(FIXTURES / f"{name}.json")
    scenario = load_scenario(SCENARIOS / f"{name}.json")
    if payloads is None or scenario is None:
        raise AssertionError("fixture ou scenario illisible")
    return payloads, scenario


class TestRejeuJ1aAcceptance(unittest.TestCase):
    def test_golden_launch_deterministe(self) -> None:
        payloads, scenario = _load_pair("golden_launch")
        first = rejeu_cycle_journal(payloads, scenario)
        second = rejeu_cycle_journal(payloads, scenario)
        self.assertEqual(first.ecarts, ())
        self.assertEqual(exit_code(first), 0)
        self.assertEqual(first.ecarts, second.ecarts)
        self.assertEqual(first.empreinte, second.empreinte)
        self.assertEqual(dict(first.observations)["issue-1"], "launch")

    def test_golden_refuse_et_wait(self) -> None:
        for name, issue, decision in (
            ("golden_refuse", "issue-2", "refuse"),
            ("golden_wait", "issue-3", "wait"),
        ):
            with self.subTest(name=name):
                payloads, scenario = _load_pair(name)
                verdict = rejeu_cycle_journal(payloads, scenario)
                self.assertEqual(verdict.ecarts, ())
                self.assertEqual(dict(verdict.observations)[issue], decision)

    def test_attendu_volontairement_faux_echoue(self) -> None:
        payloads, scenario = _load_pair("golden_launch")
        broken = type(scenario)(
            scenario.nom,
            tuple(
                type(case)(case.id, "refuse" if case.id == "issue-1" else case.attendu)
                for case in scenario.cas
            ),
        )
        verdict = rejeu_cycle_journal(payloads, broken)
        self.assertIn("issue-1", verdict.ecarts)
        self.assertEqual(exit_code(verdict), 1)

    def test_contrat_champ_interdit(self) -> None:
        payloads = load_payloads(FIXTURES / "contrat_champ_interdit.json")
        scenario = load_scenario(SCENARIOS / "contrat_negatif.json")
        if payloads is None or scenario is None:
            raise AssertionError("fixture ou scenario illisible")
        verdict = rejeu_cycle_journal(payloads, scenario)
        self.assertIn("refus", verdict.ecarts)
        self.assertEqual(dict(verdict.observations)["contrat"], "refus")

    def test_contrat_horloge_non_utc(self) -> None:
        payloads = load_payloads(FIXTURES / "contrat_bad_clock.json")
        scenario = load_scenario(SCENARIOS / "contrat_negatif.json")
        if payloads is None or scenario is None:
            raise AssertionError("fixture ou scenario illisible")
        verdict = rejeu_cycle_journal(payloads, scenario)
        self.assertIn("refus", verdict.ecarts)

    def test_kind_inconnu_status_et_environment(self) -> None:
        scenario = load_scenario(SCENARIOS / "kind_inconnu.json")
        if scenario is None:
            raise AssertionError("scenario illisible")
        for name in ("kind_inconnu_status", "kind_inconnu_environment"):
            with self.subTest(name=name):
                payloads = load_payloads(FIXTURES / f"{name}.json")
                if payloads is None:
                    raise AssertionError("fixture illisible")
                verdict = rejeu_cycle_journal(payloads, scenario)
                self.assertIn("illisible", verdict.ecarts)
                self.assertEqual(dict(verdict.observations)["kind-inconnu"], "illisible")

    def test_kind_inconnu_event(self) -> None:
        scenario = load_scenario(SCENARIOS / "kind_inconnu.json")
        payloads = load_payloads(FIXTURES / "kind_inconnu_event.json")
        if scenario is None or payloads is None:
            raise AssertionError("fixture ou scenario illisible")
        verdict = rejeu_cycle_journal(payloads, scenario)
        self.assertIn("illisible", verdict.ecarts)
        self.assertEqual(dict(verdict.observations)["kind-inconnu"], "illisible")

    def test_retour_ok_deterministe(self) -> None:
        payloads, scenario = _load_pair("retour_ok")
        first = rejeu_cycle_journal(payloads, scenario)
        second = rejeu_cycle_journal(payloads, scenario)
        self.assertEqual(first.ecarts, ())
        self.assertEqual(exit_code(first), 0)
        self.assertEqual(dict(first.observations)["contrat"], "ok")
        self.assertEqual(first.ecarts, second.ecarts)
        self.assertEqual(first.empreinte, second.empreinte)

    def test_contrat_retour_decision_invalide(self) -> None:
        payloads = load_payloads(FIXTURES / "contrat_retour_decision_invalide.json")
        scenario = load_scenario(SCENARIOS / "contrat_negatif.json")
        if payloads is None or scenario is None:
            raise AssertionError("fixture ou scenario illisible")
        verdict = rejeu_cycle_journal(payloads, scenario)
        self.assertIn("refus", verdict.ecarts)
        self.assertEqual(dict(verdict.observations)["contrat"], "refus")

    def test_contrat_retour_sha_court(self) -> None:
        payloads = load_payloads(FIXTURES / "contrat_retour_sha_court.json")
        scenario = load_scenario(SCENARIOS / "contrat_negatif.json")
        if payloads is None or scenario is None:
            raise AssertionError("fixture ou scenario illisible")
        verdict = rejeu_cycle_journal(payloads, scenario)
        self.assertIn("refus", verdict.ecarts)
        self.assertEqual(dict(verdict.observations)["contrat"], "refus")

    def test_contrat_summary_halt_cause_invalide(self) -> None:
        payloads = load_payloads(FIXTURES / "contrat_summary_halt_cause_invalide.json")
        scenario = load_scenario(SCENARIOS / "contrat_negatif.json")
        if payloads is None or scenario is None:
            raise AssertionError("fixture ou scenario illisible")
        verdict = rejeu_cycle_journal(payloads, scenario)
        self.assertIn("refus", verdict.ecarts)
        self.assertEqual(dict(verdict.observations)["contrat"], "refus")

    def test_palier_seuils_non_approuves_sans_ecriture(self) -> None:
        payloads = load_payloads(FIXTURES / "palier_non_approuves.json")
        scenario = load_scenario(SCENARIOS / "palier_non_approuves.json")
        if payloads is None or scenario is None:
            raise AssertionError("fixture ou scenario illisible")
        before_docs = POLICY.read_bytes()
        before_pkg = POLICY_PKG.read_bytes()
        seuils = load_seuils()
        self.assertFalse(seuils.approuves)
        verdict = rejeu_cycle_journal(
            payloads,
            scenario,
            seuils=seuils,
            palier_actuel="A0",
        )
        self.assertEqual(verdict.ecarts, ())
        self.assertEqual(dict(verdict.observations)["palier"], "ok")
        self.assertEqual(POLICY.read_bytes(), before_docs)
        self.assertEqual(POLICY_PKG.read_bytes(), before_pkg)

    def test_fixtures_sans_secret(self) -> None:
        banned = ("token", "dsn", "password", "ghp_", "http://", "https://")
        for path in FIXTURES.glob("*.json"):
            text = path.read_text(encoding="utf-8").casefold()
            for mark in banned:
                self.assertNotIn(mark, text, msg=path.name)
