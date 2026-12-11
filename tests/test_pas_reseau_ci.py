"""Entrée CI du contrôle S2 et refus d'un argument qui réautoriserait le réseau."""

from __future__ import annotations

import importlib.util
import io
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "ci" / "pas_reseau_ci.py"
WORKFLOW = ROOT / ".github" / "workflows" / "ci.yml"
CONFTEST = ROOT / "tests" / "conftest.py"


def _load():
    spec = importlib.util.spec_from_file_location("pas_reseau_ci_entree", SCRIPT)
    assert spec is not None and spec.loader is not None  # nosec B101 # assertion de test
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


class TestPasReseauCi(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.mod = _load()

    def test_depot_et_usage(self) -> None:
        code, sortie = self._run([])
        self.assertEqual(code, 0)
        self.assertEqual(sortie, "")
        code, sortie = self._run(["--autoriser"])
        self.assertEqual(code, 2)
        self.assertEqual(sortie, "usage\n")

    def test_url_reelle_refusee_sans_valeur(self) -> None:
        hote = "api" + "." + "github" + "." + "com"
        url = "https" + "://" + hote + "/v1"
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            script = root / "scripts" / "ci"
            script.mkdir(parents=True)
            (script / "entree.py").write_text("voir " + url + "\n", encoding="utf-8")
            code, sortie = self._run([], root=root)
        self.assertEqual(code, 1)
        self.assertIn("url ", sortie)
        self.assertNotIn(hote, sortie)
        self.assertNotIn(url, sortie)

    def test_job_test_appelle_le_controle(self) -> None:
        texte = WORKFLOW.read_text(encoding="utf-8")
        self.assertIn("\n        run: python scripts/ci/pas_reseau_ci.py\n", texte)
        self.assertIn("activer_garde", CONFTEST.read_text(encoding="utf-8"))
        self.assertIn("\n        run: pytest\n", texte)

    def _run(self, args: list[str], root: Path | None = None) -> tuple[int, str]:
        buf = io.StringIO()
        with redirect_stdout(buf):
            code = self.mod.main(args, root=ROOT if root is None else root)
        return code, buf.getvalue()
