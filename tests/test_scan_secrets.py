"""Tests unitaires pour scripts/ci/scan_secrets.py."""

from __future__ import annotations

import importlib.util
import io
import subprocess  # nosec B404 # liste fixe
import sys
import tempfile
import unittest
from contextlib import redirect_stderr
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parent.parent
SCAN_SCRIPT_PATH = REPO_ROOT / "scripts" / "ci" / "scan_secrets.py"


def _load_scan_module():
    spec = importlib.util.spec_from_file_location("scan_secrets", SCAN_SCRIPT_PATH)
    assert spec is not None and spec.loader is not None  # nosec B101 # assertion de test
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


class TestScanSecrets(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.scanner = _load_scan_module()

    def test_repository_scan_passes(self) -> None:
        findings = self.scanner.scan_repository(REPO_ROOT)
        self.assertEqual(findings, [])
        self.assertEqual(self.scanner.main([str(REPO_ROOT)]), 0)
        cli_result = subprocess.run(  # nosec B603 # liste fixe
            [sys.executable, "-B", str(SCAN_SCRIPT_PATH), str(REPO_ROOT)],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(cli_result.returncode, 0, msg=cli_result.stderr)

    def test_detects_each_secret_marker_and_ignores_git_dir(self) -> None:
        samples = [
            ("cle-privee", "-----" + "BEGIN " + "PRIVATE " + "KEY" + "-----"),
            ("jeton-github-classique", "gh" + "p_exempleTokenFactice12345"),
            ("jeton-github-fin", "github_" + "pat_exempleTokenFactice12345"),
            ("cle-aws", "AK" + "IA1234567890ABCDEF"),
            ("jeton-slack", "xo" + "xb-123456-exemple"),
            (
                "jeton-x-access-token",
                "https://" + "x-access-" + "token:valeur-fictive@example.invalid/repo.git",
            ),
            ("mot-de-passe-assigne", "pass" + "word = 'valeur-factice-interdite'"),
            ("mot-de-passe-assigne", "mot_de_" + "passe: valeur-factice-interdite"),
        ]
        for expected_rule, line in samples:
            with self.subTest(rule=expected_rule):
                findings = self.scanner.scan_text(line, path_label="exemple.txt")
                self.assertTrue(
                    any(f.rule_name == expected_rule for f in findings),
                    msg=f"Règle {expected_rule} non déclenchée.",
                )

        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            git_dir = root / ".git"
            git_dir.mkdir()
            (git_dir / "config").write_text(
                "gh" + "p_exempleDansGitIgnore12345\n",
                encoding="utf-8",
            )
            (root / "doc.md").write_text(
                "Aucun secret, jeton ou mot de passe n'est autorisé dans ce dépôt.\n",
                encoding="utf-8",
            )
            self.assertEqual(self.scanner.scan_repository(root), [])

            (root / "fuite.txt").write_text(
                "gh" + "p_exempleFuite12345\n",
                encoding="utf-8",
            )
            self.assertEqual(self.scanner.main([str(root)]), 1)

    def test_repository_history_passes(self) -> None:
        self.assertEqual(self.scanner.scan_history(REPO_ROOT), [])
        self.assertEqual(self.scanner.main(["--historique", str(REPO_ROOT)]), 0)

    def test_deleted_secret_still_fails_history_scan(self) -> None:
        secret = "gh" + "p_exempleHistorique12345"
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            self._git(root, ["init", "-q", "-b", "main"])
            self._git(root, ["config", "user.email", "bot@example.invalid"])
            self._git(root, ["config", "user.name", "bot"])
            note = root / "note.txt"
            note.write_text(secret + "\n", encoding="utf-8")
            self._git(root, ["add", "note.txt"])
            self._git(root, ["commit", "-q", "-m", "Ajoute un marqueur factice"])
            note.write_text("rien\n", encoding="utf-8")
            self._git(root, ["commit", "-q", "-am", "Retire le marqueur factice"])
            self.assertEqual(self.scanner.scan_repository(root), [])
            findings = self.scanner.scan_history(root)
            self.assertTrue(
                any(item.rule_name == "jeton-github-classique" for item in findings)
            )
            buffer = io.StringIO()
            with redirect_stderr(buffer):
                code = self.scanner.main(["--historique", str(root)])
            self.assertEqual(code, 1)
            self.assertNotIn(secret, buffer.getvalue())

    def test_history_outside_a_repository_fails_closed(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            self.assertEqual(self.scanner.main(["--historique", tmpdir]), 2)
            self.assertEqual(self.scanner.main(["--inconnu"]), 2)

    def _git(self, root: Path, args: list[str]) -> None:
        subprocess.run(  # nosec B603, B607 # liste fixe
            ["git", *args],
            cwd=root,
            check=True,
        )


if __name__ == "__main__":
    unittest.main()
