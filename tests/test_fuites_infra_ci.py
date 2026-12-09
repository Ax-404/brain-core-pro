"""Intégration du point d'entrée CI ``scripts/ci/fuites_infra.py``."""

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
SCRIPT = ROOT / "scripts" / "ci" / "fuites_infra.py"
HOST = "example.invalid"


def _load():
    spec = importlib.util.spec_from_file_location("fuites_infra_ci", SCRIPT)
    assert spec is not None and spec.loader is not None  # nosec B101 # assertion de test
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


class TestFuitesInfraCi(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.mod = _load()

    def test_fuite_et_propre(self) -> None:
        ip = "10" + "." + "8" + "." + "8" + "." + "8"
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            self._repo(repo, "propre\n")
            note = repo / "note.md"
            note.write_text(ip + "\n", encoding="utf-8")
            self._commit(repo, "fuite")
            code, out = self._run(repo)
            self.assertEqual(code, 1, msg=out)
            self.assertIn("adresse", out)
            self.assertNotIn(ip, out)
            note.write_text("propre\n", encoding="utf-8")
            self._commit(repo, "propre")
            code, out = self._run(repo)
            self.assertEqual(code, 0, msg=out)
            self.assertEqual(out, "")

    def test_git_echec(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            self._repo(repo, "propre\n")
            code, out = self._run(repo, ["--base", "absent" + "123"])
        self.assertEqual(code, 2, msg=out)
        self.assertTrue(out.strip())
        self.assertNotIn("/home", out)

    def test_section_non_utf8_refuse(self) -> None:
        mauvais = (
            b"diff --git a/mauvais.bin b/mauvais.bin\n"
            b"--- a/mauvais.bin\n+++ b/mauvais.bin\n"
            b"@@ -0,0 +1 @@\n+zz\xff\n"
        )
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            self._repo(repo, "propre\n")
            reel = self.mod._git_octets

            def _inject(root: Path, args: list[str]) -> bytes:
                return mauvais if args and args[0] == "diff" else reel(root, args)

            self.mod._git_octets = _inject  # type: ignore[method-assign]
            try:
                code, out = self._run(repo)
            finally:
                self.mod._git_octets = reel  # type: ignore[method-assign]
        self.assertEqual(code, 1, msg=out)
        self.assertIn("illisible", out)
        self.assertNotIn("\ufffd", out)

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

    def _repo(self, repo: Path, body: str) -> None:
        subprocess.run(  # nosec B603, B607 # liste fixe
            ["git", "init", "-q", "-b", "main", repo.as_posix()], check=True
        )
        subprocess.run(  # nosec B603, B607 # liste fixe
            ["git", "-C", repo, "config", "user.email", "bot@" + HOST], check=True
        )
        subprocess.run(  # nosec B603, B607 # liste fixe
            ["git", "-C", repo, "config", "user.name", "bot"], check=True
        )
        (repo / "note.md").write_text(body, encoding="utf-8")
        self._commit(repo, "base", add=True)

    def _commit(self, repo: Path, message: str, *, add: bool = True) -> None:
        if add:
            subprocess.run(  # nosec B603, B607 # liste fixe
                ["git", "-C", repo, "add", "-A"], check=True
            )
        subprocess.run(  # nosec B603, B607 # liste fixe
            ["git", "-C", repo, "commit", "-q", "-m", message], check=True
        )


if __name__ == "__main__":
    unittest.main()
