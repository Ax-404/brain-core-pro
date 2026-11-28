"""Tests unitaires pour scripts/ci/scan_secrets.py."""

from __future__ import annotations

import importlib.util
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parent.parent
SCAN_SCRIPT_PATH = REPO_ROOT / "scripts" / "ci" / "scan_secrets.py"


def _load_scan_module():
    spec = importlib.util.spec_from_file_location("scan_secrets", SCAN_SCRIPT_PATH)
    assert spec is not None and spec.loader is not None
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
        cli_result = subprocess.run(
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


if __name__ == "__main__":
    unittest.main()
