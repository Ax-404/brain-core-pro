"""Acceptation L3 : cas positifs et négatifs de la revue croisée."""

from __future__ import annotations

import io
import subprocess  # nosec B404 # liste fixe
import sys
import unittest
from contextlib import redirect_stdout
from pathlib import Path

from brain_core.revue_croisee import evaluate, main


ROOT = Path(__file__).resolve().parents[3]
SCRIPT = ROOT / "scripts" / "ci" / "revue_croisee.py"

_VALID = (
    "Objectif\n\n"
    "auteur-modele: composer\n"
    "relecteur-modele: grok-4.7\n"
    "revue: presente\n"
)


class TestL3RevueCroiseeAcceptance(unittest.TestCase):
    def test_distinct_models_with_review_pass(self) -> None:
        report = evaluate(_VALID, event="pull_request")
        self.assertTrue(report.ok)
        self.assertEqual(report.author_model, "composer")
        self.assertEqual(report.reviewer_model, "grok-4.7")

    def test_same_model_with_review_passes(self) -> None:
        text = (
            "auteur-modele: grok-4.7\n"
            "relecteur-modele: Grok-4.7\n"
            "revue: presente\n"
        )
        report = evaluate(text, event="pull_request")
        self.assertTrue(report.ok)
        self.assertEqual(report.author_model, "grok-4.7")
        self.assertEqual(report.reviewer_model, "Grok-4.7")

    def test_missing_author_fails(self) -> None:
        text = "relecteur-modele: grok-4.7\nrevue: presente\n"
        report = evaluate(text, event="pull_request")
        self.assertFalse(report.ok)
        self.assertEqual(report.reason, "champ_auteur_manquant")

    def test_missing_reviewer_fails(self) -> None:
        text = "auteur-modele: composer\nrevue: presente\n"
        report = evaluate(text, event="pull_request")
        self.assertFalse(report.ok)
        self.assertEqual(report.reason, "champ_relecteur_manquant")

    def test_falsified_fields_fail(self) -> None:
        cases = (
            "auteur-modele: a b\nrelecteur-modele: grok\nrevue: presente\n",
            "auteur-modele: a@b\nrelecteur-modele: grok\nrevue: presente\n",
            "auteur-modele: a/b\nrelecteur-modele: grok\nrevue: presente\n",
            "auteur-modele: composer\nrelecteur-modele: https://x\nrevue: presente\n",
        )
        for text in cases:
            with self.subTest(text=text.splitlines()[0]):
                report = evaluate(text, event="pull_request")
                self.assertFalse(report.ok)
                self.assertEqual(report.reason, "champ_falsifie")

    def test_absent_review_fails(self) -> None:
        text = "auteur-modele: composer\nrelecteur-modele: grok-4.7\nrevue: absente\n"
        report = evaluate(text, event="pull_request")
        self.assertFalse(report.ok)
        self.assertEqual(report.reason, "revue_absente")
        missing = "auteur-modele: composer\nrelecteur-modele: grok-4.7\n"
        report = evaluate(missing, event="pull_request")
        self.assertFalse(report.ok)
        self.assertEqual(report.reason, "revue_absente")

    def test_script_integration_exit_codes(self) -> None:
        buffer = io.StringIO()
        with redirect_stdout(buffer):
            ok = main(["--event", "pull_request", "--demande", _VALID])
        self.assertEqual(ok, 0)
        buffer = io.StringIO()
        with redirect_stdout(buffer):
            same = main(
                [
                    "--event",
                    "pull_request",
                    "--demande",
                    "auteur-modele: x\nrelecteur-modele: x\nrevue: presente\n",
                ]
            )
        self.assertEqual(same, 0)
        self.assertIn("l3: modeles distincts", buffer.getvalue())
        completed = subprocess.run(  # nosec B603 # argv fixe, sans shell
            [
                sys.executable,
                str(SCRIPT),
                "--event",
                "pull_request",
                "--demande",
                _VALID,
            ],
            check=False,
            capture_output=True,
            text=True,
            cwd=ROOT,
        )
        self.assertEqual(completed.returncode, 0)
        self.assertIn("l3: modeles distincts", completed.stdout)


if __name__ == "__main__":
    unittest.main()
