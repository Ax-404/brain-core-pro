"""Contrôles de la CI de gouvernance : nosec, pip-audit, étapes bloquantes."""

from __future__ import annotations

import importlib.util
import io
import re
import sys
import tempfile
import tokenize
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
AUDIT_PATH = ROOT / "scripts" / "ci" / "audit_dependances.py"
WORKFLOW = ROOT / ".github" / "workflows" / "ci.yml"
_NOSEC = re.compile(r"\bnosec\b", re.IGNORECASE)
_VALID_NOSEC = re.compile(
    r"^#\s*nosec:?\s*((?:B\d+\s*,\s*)*B\d+)\s+#\s*([A-Za-zÀ-ÿ][^#]*\S)\s*$"
)
_SKIPPED = frozenset({".git", ".venv", "__pycache__", ".pytest_cache"})


def _load_audit():
    spec = importlib.util.spec_from_file_location("audit_dependances", AUDIT_PATH)
    assert spec is not None and spec.loader is not None  # nosec B101 # assertion de test
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def comment_problem(comment: str) -> str | None:
    """Retourne un motif si le commentaire nosec n'a pas de code et de justification."""
    if _NOSEC.search(comment) is None:
        return None
    match = _VALID_NOSEC.fullmatch(comment.strip())
    if match is None or len(match.group(2).strip()) < 3:
        return "nosec sans code ou sans justification"
    return None


def nosec_problems(root: Path) -> list[str]:
    found: list[str] = []
    for path in _python_files(root):
        source = path.read_bytes()
        try:
            tokens = tokenize.tokenize(io.BytesIO(source).readline)
        except tokenize.TokenError:
            found.append(f"{path}: jeton illisible")
            continue
        for token in tokens:
            if token.type != tokenize.COMMENT:
                continue
            problem = comment_problem(token.string)
            if problem is not None:
                found.append(f"{path}:{token.start[0]}: {problem}")
    return found


def _python_files(root: Path) -> list[Path]:
    found: list[Path] = []
    for path in root.rglob("*.py"):
        if any(part in _SKIPPED for part in path.parts):
            continue
        if path.is_file():
            found.append(path)
    return sorted(found)


class TestNosecComments(unittest.TestCase):
    def test_a_nosec_without_a_code_or_a_reason_fails(self) -> None:
        marker = "#" + " nosec"
        self.assertIsNotNone(comment_problem(marker))
        self.assertIsNotNone(comment_problem(marker + " B603"))
        self.assertIsNotNone(comment_problem(marker + " # liste fixe"))
        self.assertIsNone(comment_problem(marker + " B603 # liste fixe"))
        self.assertIsNone(comment_problem(marker + " B603,B607 # liste fixe"))
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            target = root / "exemple.py"
            target.write_text("import os  " + marker + "\n", encoding="utf-8")
            self.assertTrue(nosec_problems(root))
            target.write_text("import os  " + marker + " B404 # liste fixe\n", encoding="utf-8")
            self.assertEqual(nosec_problems(root), [])

    def test_repository_nosec_comments_are_explicit(self) -> None:
        self.assertEqual(nosec_problems(ROOT), [])


class TestDependencyAudit(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.audit = _load_audit()

    def test_documented_file_has_no_implicit_ignore(self) -> None:
        text = (ROOT / self.audit.EXCEPTIONS_FILE).read_text(encoding="utf-8")
        exceptions = self.audit.parse_exceptions(text)
        self.assertEqual(exceptions, ())
        command = self.audit.build_audit_command("exigences.txt", ())
        self.assertIn("--strict", command)
        self.assertNotIn("--ignore-vuln", command)
        self.assertNotIn("--skip-editable", command)
        ignored = self.audit.build_audit_command("exigences.txt", ("PYSEC-0000",))
        self.assertEqual(ignored.count("--ignore-vuln"), 1)
        self.assertIn("PYSEC-0000", ignored)

    def test_only_the_local_editable_project_is_removed(self) -> None:
        local = "-e exemple#egg=brain_core"
        pins = self.audit.select_pins(("PyYAML==6.0.1", local, "pytest==9.2.0"))
        self.assertEqual(pins, ("PyYAML==6.0.1", "pytest==9.2.0"))
        with self.assertRaises(ValueError):
            self.audit.select_pins(("PyYAML==6.0.1", "-e autre-projet"))
        with self.assertRaises(ValueError):
            self.audit.select_pins(())

    def test_a_documented_row_requires_every_column(self) -> None:
        header = "| ID | Paquet | Raison | Réexamen |\n| --- | --- | --- | --- |\n"
        row = "| PYSEC-0000 | exemple | faux positif revu | 2026-12-07 |\n"
        parsed = self.audit.parse_exceptions(header + row)
        self.assertEqual(parsed[0].vuln_id, "PYSEC-0000")
        self.assertEqual(parsed[0].package, "exemple")
        self.assertEqual(parsed[0].review, "2026-12-07")
        with self.assertRaises(ValueError):
            self.audit.parse_exceptions(header + "| PYSEC-0000 | exemple |  | 2026-12-07 |\n")
        with self.assertRaises(ValueError):
            self.audit.parse_exceptions(header + row + row)


class TestBlockingWorkflow(unittest.TestCase):
    def test_workflow_adds_blocking_steps_and_full_history(self) -> None:
        text = WORKFLOW.read_text(encoding="utf-8")
        self.assertIn("fetch-depth: 0\n", text)
        self.assertIn("\n        run: python scripts/ci/audit_dependances.py\n", text)
        self.assertIn("\n        run: bandit -r src scripts tests -q\n", text)
        self.assertIn("\n        run: python scripts/ci/scan_secrets.py --historique\n", text)
        self.assertIn("\n        run: python scripts/ci/fuites_infra.py\n", text)
        self.assertIn("\n        run: python scripts/ci/import_linter_check.py\n", text)
        self.assertIn("\n        run: python scripts/ci/vulture_check.py\n", text)
        self.assertIn("\n        run: python scripts/ci/mutmut_decision.py\n", text)
        self.assertIn("jobs:\n  test:\n", text)
        self.assertNotIn("--skip", text)
        self.assertNotIn("--ignore-vuln", text)
        self.assertNotIn("continue-on-error", text)


if __name__ == "__main__":
    unittest.main()
