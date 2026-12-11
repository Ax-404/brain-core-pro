"""Intégration du signal S4 : entrée CI, renommage, plan et verrou."""

from __future__ import annotations

import importlib.util
import io
import os
import subprocess  # nosec B404 # liste fixe
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "ci" / "gouvernance_signal.py"
CI = ROOT / ".github" / "workflows" / "ci.yml"
PLAN = ROOT / "docs" / "plan-securite-machine.md"
LISTE = ROOT / "docs" / "gouvernance.yml"
DIFF = ROOT / "src" / "brain_core" / "diff_control.py"
_REFUS = "refus fusion agent"
_RESEAU = ("socket", "urllib", "httpx", "requests", "urlopen", "curl ")


def _load():
    spec = importlib.util.spec_from_file_location("gouvernance_signal_ci", SCRIPT)
    if spec is None or spec.loader is None:
        raise AssertionError(SCRIPT)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def _git(repo: Path, *args: str) -> None:
    subprocess.run(  # nosec B603, B607 # liste fixe
        ["git", "-C", repo.as_posix(), *args],
        check=True,
        capture_output=True,
    )


class TestGouvernanceSignal(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.mod = _load()

    def test_usage_et_base_absente(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            self._base(repo)
            code, texte = self._run(repo, ["--base"])
            self.assertEqual(code, 2)
            self.assertEqual(texte, "usage\n")
            code, texte = self._run(repo, ["--base", "absent123"])
            self.assertEqual(code, 2)
            self.assertIn("base absente", texte)
            self.assertNotIn(tmp, texte)

    def test_renommage_meta_reste_un_refus(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            self._base(repo)
            cible = repo / "docs" / "gouvernance.yml"
            cible.parent.mkdir()
            cible.write_text("chemins:\n  - README.md\n", encoding="utf-8")
            _git(repo, "add", "-A")
            _git(repo, "commit", "-q", "-m", "liste")
            _git(repo, "mv", "docs/gouvernance.yml", "README.md")
            _git(repo, "commit", "-q", "-m", "sortie")
            code, texte = self._run(repo)
        self.assertEqual(code, 0, msg=texte)
        self.assertIn(_REFUS, texte)
        self.assertIn("docs/gouvernance.yml", texte)

    def test_synthese_et_script_sans_reseau(self) -> None:
        source = SCRIPT.read_text(encoding="utf-8")
        for mot in _RESEAU:
            self.assertNotIn(mot, source)
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            synthese = Path(tmp) / "synthese.txt"
            self._base(repo)
            (repo / "docs").mkdir()
            (repo / "docs" / "politique.md").write_text("note\n", encoding="utf-8")
            _git(repo, "add", "-A")
            _git(repo, "commit", "-q", "-m", "liste")
            previous = os.environ.get("GITHUB_STEP_SUMMARY")
            os.environ["GITHUB_STEP_SUMMARY"] = synthese.as_posix()
            try:
                code, texte = self._run(repo)
                ecrit = synthese.read_text(encoding="utf-8")
            finally:
                if previous is None:
                    os.environ.pop("GITHUB_STEP_SUMMARY", None)
                else:
                    os.environ["GITHUB_STEP_SUMMARY"] = previous
        self.assertEqual(code, 0, msg=texte)
        self.assertNotIn(_REFUS, texte)
        self.assertIn("revue d'Axel requise", ecrit)

    def test_job_test_et_plan(self) -> None:
        workflow = CI.read_text(encoding="utf-8")
        job, _, _ = workflow.partition("\n  revue-croisee:")
        self.assertEqual(job.count("python scripts/ci/gouvernance_signal.py"), 1)
        self.assertIn("python scripts/ci/diff_control.py zones", job)
        section = _section_s4()
        self.assertNotIn("bloquée pour fusion agent", section)
        self.assertIn("sans refus général", section)
        self.assertIn("pas un refus de gouvernance", section)
        self.assertIn("liste vide ou illisible", section.casefold())
        self.assertIn("A2 ou A3", section)
        self.assertIn("A0", section)
        self.assertNotIn("s4_gouvernance_signal", LISTE.read_text(encoding="utf-8"))
        self.assertNotIn("s4_gouvernance_signal", DIFF.read_text(encoding="utf-8"))

    def _run(self, repo: Path, args: list[str] | None = None) -> tuple[int, str]:
        previous = os.environ.pop("DIFF_CONTROL_BASE", None)
        buf = io.StringIO()
        try:
            with redirect_stdout(buf):
                code = self.mod.main(args or [], root=repo)
        finally:
            if previous is not None:
                os.environ["DIFF_CONTROL_BASE"] = previous
        return code, buf.getvalue()

    def _base(self, repo: Path) -> None:
        _git(repo, "init", "-q", "-b", "main")
        _git(repo, "config", "user.email", "bot@" + "example.invalid")
        _git(repo, "config", "user.name", "bot")
        (repo / "note.txt").write_text("base\n", encoding="utf-8")
        _git(repo, "add", "note.txt")
        _git(repo, "commit", "-q", "-m", "base")


def _section_s4() -> str:
    texte = PLAN.read_text(encoding="utf-8")
    debut = texte.index("#### S4")
    fin = texte.index("#### S5")
    return texte[debut:fin]
