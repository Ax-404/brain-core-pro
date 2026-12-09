"""Contrôles unitaires L3 : parsing, refus, branchement CI."""

from __future__ import annotations

import io
import os
import unittest
from contextlib import redirect_stdout
from pathlib import Path

from brain_core.revue_croisee import (
    OK_MARK,
    QUIET_MARK,
    evaluate,
    main,
    parse_declaration,
    render,
)


ROOT = Path(__file__).resolve().parents[1]
WORKFLOW = ROOT / ".github" / "workflows" / "ci.yml"
SCRIPT = ROOT / "scripts" / "ci" / "revue_croisee.py"


class TestParseDeclaration(unittest.TestCase):
    def test_keys_are_read_case_insensitively(self) -> None:
        text = (
            "Auteur-Modele: composer\n"
            "Relecteur-Modele: grok-4.7\n"
            "Revue: presente\n"
        )
        found = parse_declaration(text)
        self.assertEqual(found["auteur-modele"], "composer")
        self.assertEqual(found["relecteur-modele"], "grok-4.7")
        self.assertEqual(found["revue"], "presente")

    def test_unrelated_lines_are_ignored(self) -> None:
        text = "## Objectif\n\nauteur-modele: a\nfoo: bar\nrelecteur-modele: b\nrevue: presente\n"
        found = parse_declaration(text)
        self.assertEqual(set(found), {"auteur-modele", "relecteur-modele", "revue"})


class TestEvaluate(unittest.TestCase):
    def test_push_without_body_is_quiet(self) -> None:
        report = evaluate("", event="push")
        self.assertTrue(report.ok)
        self.assertEqual(report.reason, "quiet")
        self.assertEqual(render(report), QUIET_MARK + "\n")

    def test_pull_request_requires_declaration(self) -> None:
        report = evaluate("", event="pull_request")
        self.assertFalse(report.ok)
        self.assertEqual(report.reason, "champ_auteur_manquant")

    def test_same_model_is_refused(self) -> None:
        text = "auteur-modele: Composer\nrelecteur-modele: composer\nrevue: presente\n"
        report = evaluate(text, event="pull_request")
        self.assertFalse(report.ok)
        self.assertEqual(report.reason, "meme_modele")

    def test_falsified_token_is_refused(self) -> None:
        text = (
            "auteur-modele: https://example.invalid/x\n"
            "relecteur-modele: grok\n"
            "revue: presente\n"
        )
        report = evaluate(text, event="pull_request")
        self.assertFalse(report.ok)
        self.assertEqual(report.reason, "champ_falsifie")

    def test_missing_review_is_refused(self) -> None:
        text = "auteur-modele: composer\nrelecteur-modele: grok-4.7\n"
        report = evaluate(text, event="pull_request")
        self.assertFalse(report.ok)
        self.assertEqual(report.reason, "revue_absente")

    def test_valid_declaration_passes(self) -> None:
        text = (
            "auteur-modele: composer\n"
            "relecteur-modele: grok-4.7\n"
            "revue: presente\n"
        )
        report = evaluate(text, event="pull_request")
        self.assertTrue(report.ok)
        self.assertEqual(report.reason, "ok")
        self.assertIn(OK_MARK, render(report))


class TestMainAndWorkflow(unittest.TestCase):
    def test_main_exit_codes(self) -> None:
        buffer = io.StringIO()
        with redirect_stdout(buffer):
            code = main(["--event", "push", "--demande", ""])
        self.assertEqual(code, 0)
        self.assertIn(QUIET_MARK, buffer.getvalue())
        buffer = io.StringIO()
        with redirect_stdout(buffer):
            code = main(
                [
                    "--event",
                    "pull_request",
                    "--demande",
                    "auteur-modele: a\nrelecteur-modele: a\nrevue: presente\n",
                ]
            )
        self.assertEqual(code, 1)
        self.assertIn("meme_modele", buffer.getvalue())

    def test_env_is_read_when_flags_absent(self) -> None:
        previous = {
            "L3_REVUE_DEMANDE": os.environ.get("L3_REVUE_DEMANDE"),
            "L3_REVUE_EVENT": os.environ.get("L3_REVUE_EVENT"),
        }
        os.environ["L3_REVUE_EVENT"] = "pull_request"
        os.environ["L3_REVUE_DEMANDE"] = (
            "auteur-modele: composer\nrelecteur-modele: grok\nrevue: presente\n"
        )
        try:
            buffer = io.StringIO()
            with redirect_stdout(buffer):
                code = main([])
            self.assertEqual(code, 0)
            self.assertIn(OK_MARK, buffer.getvalue())
        finally:
            for key, value in previous.items():
                if value is None:
                    os.environ.pop(key, None)
                else:
                    os.environ[key] = value

    def test_blocking_step_stays_in_the_test_job(self) -> None:
        text = WORKFLOW.read_text(encoding="utf-8")
        self.assertIn("revue_croisee.py", text)
        self.assertIn("L3_REVUE_DEMANDE", text)
        self.assertIn("L3_REVUE_EVENT", text)
        self.assertIn("jobs:\n  test:\n", text)
        self.assertTrue(SCRIPT.is_file())
        self.assertNotIn("continue-on-error", text)


if __name__ == "__main__":
    unittest.main()
