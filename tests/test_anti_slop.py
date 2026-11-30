"""Contrôles anti-slop hors réseau. L'hôte d'exemple reste example.invalid."""

from __future__ import annotations

import unittest
from pathlib import Path

from brain_core.anti_slop import (
    BANNED_TERMS,
    CODE_RULES,
    COMPLEXITY_LIMITS,
    DESIGN_EXECUTE,
    DESIGN_MODE,
    DUPLICATION_LINE_THRESHOLD,
    FILE_LINE_SIGNAL,
    RUFF_CODES,
    UNPROVEN_CLAIMS,
    WRITING_RULES,
    CodeFile,
    RuffHit,
    WritingInput,
    check_code,
    check_writing,
    code_is_selected,
    main_writing,
    parse_added_python,
    project_select,
    resolve_base,
    ruff_codes_to_run,
    status_for,
)


ROOT = Path(__file__).resolve().parents[1]
HOST = "example.invalid"


def _doc(text: str) -> WritingInput:
    return WritingInput(documents=(("docs/note.md", text),))


def _py(path: str, added: tuple[str, ...], line_count: int = 3) -> CodeFile:
    return CodeFile(path=path, added=added, added_lines=frozenset(range(1, len(added) + 1)), line_count=line_count)


class TestAntiSlopWriting(unittest.TestCase):
    def test_mode_a_blocks_terms_claims_emoji_and_short_commits(self) -> None:
        self.assertFalse(DESIGN_EXECUTE)
        banned = check_writing("a", _doc("Un texte fluide."))
        self.assertTrue(any(item.rule == "termes" and item.blocks for item in banned))
        self.assertEqual(status_for("a", banned), 1)
        self.assertEqual(check_writing(DESIGN_MODE, _doc("Un texte fluide.")), ())
        self.assertEqual(status_for(DESIGN_MODE, banned), 0)

        claim = check_writing("a", _doc("Le livrable est production-ready."))
        self.assertEqual(status_for("a", claim), 1)
        advisory = check_writing("b", _doc("Le livrable est production-ready."))
        self.assertTrue(advisory)
        self.assertEqual(status_for("b", advisory), 0)
        self.assertFalse(any(item.rule == "termes" for item in check_writing("b", _doc("Un texte fluide."))))

        emoji = check_writing("a", _doc("Texte \U0001F389"))
        self.assertEqual(status_for("a", emoji), 1)
        short = check_writing("a", WritingInput(commits=("Fix bug",)))
        generic = check_writing("a", WritingInput(commits=("Update file\n",)))
        merge = check_writing("a", WritingInput(commits=("Merge branch courte\n",)))
        self.assertEqual(status_for("a", short), 1)
        self.assertEqual(status_for("a", generic), 1)
        self.assertEqual(merge, ())

    def test_signals_do_not_block_alone_and_mode_c_reports_them(self) -> None:
        bold = "Un **mot** puis un **autre**."
        dashes = "Un — deux — trois — fin."
        signal = check_writing("a", _doc(bold + "\n\n" + dashes))
        self.assertTrue(signal)
        self.assertTrue(all(not item.blocks for item in signal))
        self.assertEqual(status_for("a", signal), 0)
        reported = check_writing("c", _doc(bold))
        self.assertTrue(any(item.rule == "gras" for item in reported))
        self.assertEqual(status_for("c", reported), 0)
        titles = "# Un\n\n# Deux\n\nligne\n"
        ratio = check_writing("b", _doc(titles))
        self.assertTrue(any(item.rule == "ratio" for item in ratio))
        self.assertEqual(status_for("b", ratio), 0)
        self.assertEqual(check_writing("a", _doc("Un **seul** gras et un — tiret.")), ())

    def test_recorded_terms_and_repository_documents(self) -> None:
        self.assertEqual(len(BANNED_TERMS), 17)
        self.assertIn("robuste", BANNED_TERMS)
        self.assertIn("game-changer", BANNED_TERMS)
        self.assertIn("pivotal", BANNED_TERMS)
        self.assertEqual(UNPROVEN_CLAIMS, ("production-ready", "entièrement sécurisé", "tests complets"))
        modes = {mode for rule in (*WRITING_RULES, *CODE_RULES) for mode in rule.modes}
        self.assertEqual(modes, {"a", "b", "c"})
        documents: list[tuple[str, str]] = []
        readme = ROOT / "README.md"
        documents.append(("README.md", readme.read_text(encoding="utf-8")))
        for path in sorted((ROOT / "docs").rglob("*.md")):
            relative = path.relative_to(ROOT).as_posix()
            documents.append((relative, path.read_text(encoding="utf-8")))
        found = check_writing("a", WritingInput(documents=tuple(documents)))
        self.assertFalse(any(item.blocks for item in found))
        self.assertEqual(status_for("a", found), 0)


class TestAntiSlopCode(unittest.TestCase):
    def test_diff_rules_and_ruff_codes_already_selected(self) -> None:
        selected = frozenset({"E", "F", "W"})
        codes = ruff_codes_to_run(selected)
        self.assertNotIn("F401", codes)
        self.assertNotIn("F841", codes)
        self.assertNotIn("E722", codes)
        self.assertIn("ERA001", codes)
        self.assertIn("T201", codes)
        self.assertIn("BLE001", codes)
        self.assertTrue(code_is_selected("F401", selected))
        self.assertFalse(code_is_selected("ERA001", selected))
        self.assertEqual(COMPLEXITY_LIMITS["C901"], 10)
        self.assertEqual(COMPLEXITY_LIMITS["PLR0913"], 6)
        self.assertIn("F401", RUFF_CODES)
        text = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
        self.assertEqual(project_select(text), selected)

        repeated = tuple(f"ligne {index}" for index in range(DUPLICATION_LINE_THRESHOLD))
        duplicated = check_code("a", (_py("src/a.py", repeated), _py("src/b.py", repeated)))
        self.assertTrue(any(item.rule == "duplication" and item.blocks for item in duplicated))
        self.assertEqual(check_code(DESIGN_MODE, (_py("src/a.py", repeated),)), ())

        long_file = _py("src/long.py", ("x = 1",), line_count=FILE_LINE_SIGNAL + 1)
        signal = check_code("a", (long_file,))
        self.assertTrue(any(item.rule == "lignes-fichier" and not item.blocks for item in signal))
        self.assertEqual(status_for("a", signal), 0)

    def test_added_lines_block_or_signal_without_a_new_tool(self) -> None:
        todo = _py("src/note.py", ("x = 1  # TO" + "DO plus tard",))
        self.assertEqual(status_for("a", check_code("a", (todo,))), 1)
        referenced = _py("src/note.py", ("x = 1  # TO" + "DO #12",))
        self.assertFalse(any(item.rule == "todo" for item in check_code("a", (referenced,))))

        skipped = _py("tests/test_note.py", ("@pytest.mark." + "skip",))
        self.assertTrue(any(item.rule == "skip" for item in check_code("a", (skipped,))))
        kept = _py("src/note.py", ("@pytest.mark." + "skip",))
        self.assertFalse(any(item.rule == "skip" for item in check_code("a", (kept,))))

        loose = _py("src/note.py", ("valeur: " + "Any", "# type: " + "ignore"))
        self.assertTrue(any(item.rule == "annotation" for item in check_code("a", (loose,))))
        narrative = _py("src/note.py", ("# maintenant on explique le flux",))
        story = check_code("b", (narrative,))
        self.assertTrue(any(item.rule == "narratif" and not item.blocks for item in story))
        self.assertEqual(status_for("b", story), 0)
        named = _py("src/helpers.py", ("x = 1",))
        self.assertTrue(any(item.rule == "fourre-tout" for item in check_code("c", (named,))))

        hits = (RuffHit(code="T201", path="src/note.py", line=1),)
        printed = check_code("a", (_py("src/note.py", ("afficher()",)),), hits)
        self.assertEqual(status_for("a", printed), 1)
        advisory = check_code("b", (_py("src/note.py", ("afficher()",)),), hits)
        self.assertEqual(status_for("b", advisory), 0)
        broad = (RuffHit(code="BLE001", path="src/note.py", line=1),)
        self.assertEqual(status_for("a", check_code("a", (_py("src/note.py", ("pass",)),), broad)), 1)

    def test_base_comes_from_the_request_or_the_parent(self) -> None:
        self.assertEqual(resolve_base(None, "HEAD^"), "HEAD^")
        self.assertEqual(resolve_base("0" * 40, "abc123"), "abc123")
        self.assertEqual(resolve_base("demande-sha", "abc123"), "demande-sha")
        with self.assertRaises(ValueError):
            resolve_base(f"https://{HOST}/org/projet", "HEAD^")
        diff = "\n".join(
            [
                "diff --git a/src/a.py b/src/a.py",
                "--- a/src/a.py",
                "+++ b/src/a.py",
                "@@ -0,0 +4,2 @@",
                "+une",
                "+deux",
            ]
        )
        self.assertEqual(parse_added_python(diff), {"src/a.py": frozenset({4, 5})})
        self.assertEqual(parse_added_python("+++ b/notes.md\n@@ -0,0 +1 @@\n+texte"), {})
        self.assertEqual(main_writing(["--mode", DESIGN_MODE]), 0)


class TestAntiSlopBoundaries(unittest.TestCase):
    def test_flags_and_sources_stay_in_place(self) -> None:
        rules = (ROOT / "docs" / "regles-anti-slop.yml").read_text(encoding="utf-8")
        self.assertEqual(
            rules,
            "secrets_interdits: true\necriture_directe_branche_defaut_interdite: true\n",
        )
        policy = (ROOT / "docs" / "politique-autonomie.yml").read_text(encoding="utf-8")
        self.assertIn("auto_merge: false", policy)
        self.assertIn("mission_launch: A0", policy)
        for name in ("issue", "code", "approve", "merge", "deploy", "policy_change", "scope_change"):
            self.assertIn(f"{name}: A0", policy)
        source = (ROOT / "src" / "brain_core" / "anti_slop.py").read_text(encoding="utf-8")
        workflow = (ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
        for needle in ("vulture", "gitea", "webhook", "github.com", "://"):
            self.assertNotIn(needle, source)
            self.assertNotIn(needle, workflow)
        self.assertIn("anti_slop_ecriture.py", workflow)
        self.assertIn("anti_slop_code.py", workflow)
        self.assertIn("ruff check .", workflow)
        self.assertIn("pytest", workflow)
        document = (ROOT / "docs" / "regles-anti-slop.md").read_text(encoding="utf-8")
        self.assertIn("secrets_interdits", document)
        self.assertIn("ecriture_directe_branche_defaut_interdite", document)
        self.assertIn("mode design", document.casefold())


if __name__ == "__main__":
    unittest.main()
