"""Unitaires compacts — le nominal S6 est couvert par l'acceptation."""

from __future__ import annotations

import io
import os
import unittest
from contextlib import redirect_stdout
from pathlib import Path

import yaml

from brain_core.ci_tete import CommitConnu, JobCi, PreuveCi
from brain_core.revue_croisee import (
    OK_MARK,
    QUIET_MARK,
    ControleLot,
    controler_lot,
    evaluate,
    main,
    parse_declaration,
    render,
    rejouer_lot,
    rendre_lot,
)


ROOT = Path(__file__).resolve().parents[1]
WORKFLOW = ROOT / ".github" / "workflows" / "ci.yml"
SCRIPT = ROOT / "scripts" / "ci" / "revue_croisee.py"
HEAD = "a" * 40
PARENT = "b" * 40
CONNUS = (CommitConnu(HEAD, (PARENT,)), CommitConnu(PARENT, ()))
_CORPS = "auteur-modele: composer\nrelecteur-modele: grok-4.7\nrevue: presente\n"


class TestDeclarationCompact(unittest.TestCase):
    def test_parse_et_evaluer(self) -> None:
        found = parse_declaration(
            "Auteur-Modele: composer\nRelecteur-Modele: grok-4.7\nRevue: presente\n"
        )
        self.assertEqual(found["auteur-modele"], "composer")
        report = evaluate(_CORPS, event="pull_request")
        self.assertTrue(report.ok)
        self.assertIn(OK_MARK, render(report))
        same = evaluate(
            "auteur-modele: grok-4.7\nrelecteur-modele: grok-4.7\nrevue: presente\n",
            event="pull_request",
        )
        self.assertTrue(same.ok)
        self.assertEqual(same.author_model, "grok-4.7")
        self.assertEqual(evaluate("", event="push").reason, "quiet")
        self.assertEqual(
            evaluate(
                "auteur-modele: composer\nauteur-modele: grok\nrevue: presente\n",
                event="pull_request",
            ).reason,
            "cle_divergente",
        )


class TestLotCompact(unittest.TestCase):
    def test_succes_refus_et_rendu(self) -> None:
        preuve = PreuveCi(HEAD, (JobCi("test", "completed", "success"),))
        ok = controler_lot(HEAD, _CORPS, preuve, CONNUS, "pull_request", "")
        self.assertEqual(ok, ControleLot(True, "ok", HEAD, "composer", "grok-4.7"))
        self.assertIn(f"{HEAD[:7]} {HEAD}", rendre_lot(ok))
        self.assertEqual(rejouer_lot(HEAD[:7], HEAD, _CORPS, CONNUS, "pull_request"), ok)
        self.assertEqual(
            controler_lot(
                HEAD,
                _CORPS,
                PreuveCi(PARENT, preuve.jobs),
                CONNUS,
                "pull_request",
                "",
            ),
            ControleLot(False, "ancetre", "", "", ""),
        )
        self.assertEqual(
            controler_lot(HEAD, "", preuve, CONNUS, "push", ""),
            ControleLot(True, "quiet", "", "", ""),
        )


class TestMainAndWorkflow(unittest.TestCase):
    def test_main_historique_et_tete(self) -> None:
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
                    _CORPS,
                    "--tete",
                    HEAD,
                ]
            )
        self.assertEqual(code, 0)
        self.assertIn(f"{HEAD[:7]} {HEAD}", buffer.getvalue())

    def test_env_sans_tete(self) -> None:
        previous = {
            "L3_REVUE_DEMANDE": os.environ.get("L3_REVUE_DEMANDE"),
            "L3_REVUE_EVENT": os.environ.get("L3_REVUE_EVENT"),
        }
        os.environ.pop("L3_REVUE_TETE", None)
        os.environ["L3_REVUE_EVENT"] = "pull_request"
        os.environ["L3_REVUE_DEMANDE"] = _CORPS
        try:
            buffer = io.StringIO()
            with redirect_stdout(buffer):
                code = main([])
            self.assertEqual(code, 0)
            self.assertIn(OK_MARK, buffer.getvalue())
            self.assertNotIn(HEAD, buffer.getvalue())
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
        doc = yaml.safe_load(text)
        self.assertIn("revue-croisee", doc["jobs"])
        job = doc["jobs"]["revue-croisee"]
        self.assertEqual(job.get("needs"), "test")
        self.assertIn("pull_request", str(job.get("if", "")))
        self.assertIn("always()", str(job.get("if", "")))
        self.assertIn("needs.test.result", text)


if __name__ == "__main__":
    unittest.main()
