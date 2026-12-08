"""Contrôles des outils L2+ : vulture, mutmut, import-linter, hors réseau."""

from __future__ import annotations

import importlib.util
import sys
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
WORKFLOW = ROOT / ".github" / "workflows" / "ci.yml"
NIGHT = ROOT / ".github" / "workflows" / "mutmut-nuit.yml"


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None  # nosec B101 # assertion de test
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


class TestVultureExceptions(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.mod = _load("vulture_check", ROOT / "scripts" / "ci" / "vulture_check.py")

    def test_documented_file_has_no_implicit_ignore(self) -> None:
        text = (ROOT / self.mod.EXCEPTIONS_FILE).read_text(encoding="utf-8")
        exceptions = self.mod.parse_exceptions(text)
        self.assertEqual(exceptions, ())
        findings = self.mod.parse_findings(
            "src/brain_core/exemple.py:1: unused function 'orphan' (80% confidence)\n"
        )
        self.assertEqual(len(findings), 1)
        leftover = self.mod.unexplained(findings, exceptions)
        self.assertEqual(leftover[0].name, "orphan")

    def test_a_documented_row_is_accepted(self) -> None:
        header = (
            "| Symbole | Fichier | Raison | Réexamen |\n"
            "| --- | --- | --- | --- |\n"
        )
        row = "| orphan | src/brain_core/exemple.py | faux positif revu | 2026-12-09 |\n"
        exceptions = self.mod.parse_exceptions(header + row)
        findings = self.mod.parse_findings(
            "src/brain_core/exemple.py:1: unused function 'orphan' (80% confidence)\n"
        )
        self.assertEqual(self.mod.unexplained(findings, exceptions), ())
        with self.assertRaises(ValueError):
            self.mod.parse_exceptions(header + "| orphan | src/x.py |  | 2026-12-09 |\n")


class TestMutmutSeuil(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.mod = _load("mutmut_decision", ROOT / "scripts" / "ci" / "mutmut_decision.py")

    def test_seuil_file_lists_decision_modules(self) -> None:
        config = self.mod.parse_seuil((ROOT / self.mod.SEUIL_FILE).read_text(encoding="utf-8"))
        self.assertGreaterEqual(config.seuil, 0.75)
        self.assertLessEqual(config.seuil, 1.0)
        self.assertIn("src/brain_core/environnement.py", config.modules)
        self.assertIn("src/brain_core/qualification.py", config.modules)
        self.assertEqual(
            self.mod.mutation_score(8, 2),
            0.8,
        )
        self.assertEqual(self.mod.mutation_score(0, 0), 1.0)

    def test_selected_modules_intersect_the_diff(self) -> None:
        modules = (
            "src/brain_core/environnement.py",
            "src/brain_core/qualification.py",
        )
        self.assertEqual(
            self.mod.selected_modules(modules, ("README.md",), full=False),
            (),
        )
        self.assertEqual(
            self.mod.selected_modules(
                modules,
                ("src/brain_core/qualification.py", "docs/x.md"),
                full=False,
            ),
            ("src/brain_core/qualification.py",),
        )
        self.assertEqual(
            self.mod.selected_modules(modules, (), full=True),
            modules,
        )


class TestL2PlusWorkflow(unittest.TestCase):
    def test_blocking_steps_stay_in_the_test_job(self) -> None:
        text = WORKFLOW.read_text(encoding="utf-8")
        self.assertIn("import_linter_check.py", text)
        self.assertIn("vulture_check.py", text)
        self.assertIn("mutmut_decision.py", text)
        self.assertIn("jobs:\n  test:\n", text)
        self.assertNotIn("continue-on-error", text)
        night = NIGHT.read_text(encoding="utf-8")
        self.assertIn("schedule:", night)
        self.assertIn("mutmut_decision.py --full", night)
        self.assertNotIn("secrets:", night)


if __name__ == "__main__":
    unittest.main()
