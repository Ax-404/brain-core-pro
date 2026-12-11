"""Entrée CI du contrôle S3 : plage git locale, sans réseau."""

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
SCRIPT = ROOT / "scripts" / "ci" / "identite_agent.py"
WORKFLOW = ROOT / ".github" / "workflows" / "ci.yml"
LOGIN = "brain-pro-dev-bot[bot]"
HOST = "example.invalid"
_RESEAU = ("urllib", "httpx", "requests", "urlopen", "socket")


def _load():
    spec = importlib.util.spec_from_file_location("identite_agent_ci", SCRIPT)
    assert spec is not None and spec.loader is not None  # nosec B101 # assertion de test
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


class TestIdentiteAgentCi(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.mod = _load()

    def test_job_test_appelle_le_module(self) -> None:
        flux = WORKFLOW.read_text(encoding="utf-8")
        self.assertIn("\n        run: python scripts/ci/identite_agent.py\n", flux)
        self.assertIn("DIFF_CONTROL_BASE:", flux)
        self.assertIn(
            "IDENTITE_TETE: ${{ github.event.pull_request.head.sha }}\n"
            "        run: python scripts/ci/identite_agent.py\n",
            flux,
        )
        source = SCRIPT.read_text(encoding="utf-8")
        self.assertIn("from brain_core.identite_agent import controler_plage, rendre", source)
        for mot in _RESEAU:
            self.assertNotIn(mot, source)

    def test_plage_acceptee(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            base = self._base(repo)
            self._commit(repo, "lot conforme", LOGIN, LOGIN)
            code, sortie = self._run(repo, ["--base", base])
        self.assertEqual(code, 0, msg=sortie)
        self.assertEqual(sortie, "")

    def test_ecart_et_login(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            base = self._base(repo)
            self._commit(repo, "auteur et committer distincts", LOGIN, "autre")
            code, sortie = self._run(repo, ["--base", base])
        self.assertEqual(code, 1, msg=sortie)
        self.assertEqual(sortie, "ecart\n")
        self.assertNotIn(LOGIN, sortie)
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            base = self._base(repo)
            self._commit(repo, "identite hors login", "cursor-agent", "cursor-agent")
            code, sortie = self._run(repo, ["--base", base])
        self.assertEqual(code, 1, msg=sortie)
        self.assertEqual(sortie, "login\n")

    def test_usage_et_base_absente(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            self._base(repo)
            code, sortie = self._run(repo, ["--autoriser"])
            self.assertEqual((code, sortie), (2, "usage\n"))
            code, sortie = self._run(repo, ["--base", "absent123"])
        self.assertEqual(code, 2, msg=sortie)
        self.assertIn("base absente", sortie)
        self.assertNotIn("/home", sortie)

    def test_fusion_hors_tete_de_demande(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            base = self._base(repo)
            self._branche(repo)
            self._commit(repo, "lot conforme", LOGIN, LOGIN)
            tete = self._sha(repo)
            subprocess.run(  # nosec B603, B607 # liste fixe
                ["git", "-C", repo, "checkout", "-q", "main"],
                check=True,
            )
            self._merge(repo, "fusion de la forge", LOGIN, "forge")
            code, sortie = self._run(repo, ["--base", base], tete=tete)
            self.assertEqual((code, sortie), (0, ""))
            code, sortie = self._run(repo, ["--base", base])
            self.assertEqual((code, sortie), (1, "ecart\n"))

    def test_commit_hors_login_reste_refuse(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            base = self._base(repo)
            self._branche(repo)
            self._commit(repo, "identite hors login", "cursor-agent", "cursor-agent")
            tete = self._sha(repo)
            subprocess.run(  # nosec B603, B607 # liste fixe
                ["git", "-C", repo, "checkout", "-q", "main"],
                check=True,
            )
            self._merge(repo, "fusion de la forge", LOGIN, "forge")
            code, sortie = self._run(repo, ["--base", base], tete=tete)
        self.assertEqual((code, sortie), (1, "login\n"))

    def test_push_fusion_humaine_hors_lot(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            base = self._base(repo)
            self._branche(repo)
            self._commit(repo, "lot conforme", LOGIN, LOGIN)
            tete = self._sha(repo)
            subprocess.run(  # nosec B603, B607 # liste fixe
                ["git", "-C", repo, "checkout", "-q", "main"],
                check=True,
            )
            self._merge(repo, "fusion humaine", "ZtoH", "GitHub", courriel="humain", autre="forge")
            code, sortie = self._run(repo, ["--base", base])
            self.assertEqual((code, sortie), (0, ""))
            code, sortie = self._run(repo, ["--base", base], tete=tete)
        self.assertEqual((code, sortie), (0, ""))

    def test_push_commit_simple_hors_login(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            base = self._base(repo)
            self._branche(repo)
            self._commit(repo, "identite hors login", "cursor-agent", "cursor-agent")
            subprocess.run(  # nosec B603, B607 # liste fixe
                ["git", "-C", repo, "checkout", "-q", "main"],
                check=True,
            )
            self._merge(repo, "fusion humaine", "ZtoH", "GitHub", courriel="humain", autre="forge")
            code, sortie = self._run(repo, ["--base", base])
        self.assertEqual((code, sortie), (1, "login\n"))
        self.assertNotIn("cursor-agent", sortie)
        self.assertNotIn("ZtoH", sortie)

    def test_commit_simple_ecart_reste_refuse(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            base = self._base(repo)
            self._commit(repo, "ecart simple", "ZtoH", "GitHub", courriel="humain", autre="forge")
            code, sortie = self._run(repo, ["--base", base])
        self.assertEqual((code, sortie), (1, "ecart\n"))

    def test_fusion_meme_identite_hors_login_reste_refuse(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            base = self._base(repo)
            self._branche(repo)
            self._commit(repo, "lot conforme", LOGIN, LOGIN)
            subprocess.run(  # nosec B603, B607 # liste fixe
                ["git", "-C", repo, "checkout", "-q", "main"],
                check=True,
            )
            self._merge(repo, "fusion meme identite", "cursor-agent", "cursor-agent")
            code, sortie = self._run(repo, ["--base", base])
        self.assertEqual((code, sortie), (1, "login\n"))

    def test_plage_vide(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            base = self._base(repo)
            code, sortie = self._run(repo, ["--base", base])
        self.assertEqual(code, 1, msg=sortie)
        self.assertEqual(sortie, "illisible\n")

    def _run(self, repo: Path, args: list[str], *, tete: str | None = None) -> tuple[int, str]:
        previous = os.environ.pop("DIFF_CONTROL_BASE", None)
        precedente = os.environ.pop("IDENTITE_TETE", None)
        if tete is not None:
            os.environ["IDENTITE_TETE"] = tete
        buf = io.StringIO()
        try:
            with redirect_stdout(buf):
                code = self.mod.main(args, root=repo)
        finally:
            if previous is not None:
                os.environ["DIFF_CONTROL_BASE"] = previous
            if precedente is None:
                os.environ.pop("IDENTITE_TETE", None)
            else:
                os.environ["IDENTITE_TETE"] = precedente
        return code, buf.getvalue()

    def _base(self, repo: Path) -> str:
        subprocess.run(  # nosec B603, B607 # liste fixe
            ["git", "init", "-q", "-b", "main", repo.as_posix()],
            check=True,
        )
        subprocess.run(  # nosec B603, B607 # liste fixe
            ["git", "-C", repo, "config", "commit.gpgsign", "false"],
            check=True,
        )
        (repo / "note.md").write_text("base\n", encoding="utf-8")
        self._commit(repo, "commit de base", "base", "base")
        return self._sha(repo)

    def _branche(self, repo: Path) -> None:
        subprocess.run(  # nosec B603, B607 # liste fixe
            ["git", "-C", repo, "checkout", "-q", "-b", "demande"],
            check=True,
        )

    def _sha(self, repo: Path) -> str:
        return subprocess.check_output(  # nosec B603, B607 # liste fixe
            ["git", "-C", repo, "rev-parse", "HEAD"],
            text=True,
        ).strip()

    def _merge(
        self,
        repo: Path,
        message: str,
        author: str,
        committer: str,
        *,
        courriel: str = "bot",
        autre: str | None = None,
    ) -> None:
        env = os.environ.copy()
        env["GIT_AUTHOR_NAME"] = author
        env["GIT_COMMITTER_NAME"] = committer
        env["GIT_AUTHOR_EMAIL"] = courriel + "@" + HOST
        env["GIT_COMMITTER_EMAIL"] = (autre or courriel) + "@" + HOST
        subprocess.run(  # nosec B603, B607 # liste fixe
            ["git", "-C", repo, "merge", "--no-ff", "-q", "-m", message, "demande"],
            check=True,
            env=env,
        )

    def _commit(
        self,
        repo: Path,
        message: str,
        author: str,
        committer: str,
        *,
        courriel: str = "bot",
        autre: str | None = None,
    ) -> None:
        note = repo / "note.md"
        deja = note.read_text(encoding="utf-8") if note.is_file() else ""
        note.write_text(deja + message + "\n", encoding="utf-8")
        env = os.environ.copy()
        env["GIT_AUTHOR_NAME"] = author
        env["GIT_COMMITTER_NAME"] = committer
        env["GIT_AUTHOR_EMAIL"] = courriel + "@" + HOST
        env["GIT_COMMITTER_EMAIL"] = (autre or courriel) + "@" + HOST
        subprocess.run(  # nosec B603, B607 # liste fixe
            ["git", "-C", repo, "add", "-A"],
            check=True,
            env=env,
        )
        subprocess.run(  # nosec B603, B607 # liste fixe
            ["git", "-C", repo, "commit", "-q", "-m", message],
            check=True,
            env=env,
        )
