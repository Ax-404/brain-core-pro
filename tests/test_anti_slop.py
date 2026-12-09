"""Contrôles anti-slop hors réseau. L'hôte d'exemple reste example.invalid."""

from __future__ import annotations

import io
import subprocess  # nosec B404 # liste fixe
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

from brain_core.anti_slop import (
    RULES_FILE,
    CodeFile,
    RuffHit,
    WritingInput,
    check_code,
    check_writing,
    code_is_selected,
    diff_churn,
    load_rules,
    main_code,
    main_writing,
    parse_added_python,
    project_select,
    reference_refused,
    resolve_base,
    ruff_codes_to_run,
    ruff_command,
    select_documents,
    status_for,
)


ROOT = Path(__file__).resolve().parents[1]
HOST = "example.invalid"
RULES = load_rules((ROOT / RULES_FILE).read_text(encoding="utf-8"))
TEXT = (ROOT / RULES_FILE).read_text(encoding="utf-8")


def _doc(text: str) -> WritingInput:
    return WritingInput(documents=(("docs/note.md", text),))


def _py(path: str, added: tuple[str, ...], line_count: int = 3) -> CodeFile:
    return CodeFile(path, added, frozenset(range(1, len(added) + 1)), line_count)


def _copies(window: int) -> tuple[CodeFile, ...]:
    lines = tuple(f"valeur = {index}" for index in range(window))
    return (_py("src/a.py", lines), _py("src/b.py", lines))


def _named(rule: str, found: tuple) -> bool:
    return any(item.rule == rule for item in found)


def _commit_pair(repo: Path) -> None:
    repo.mkdir()
    subprocess.run(["git", "init", "-q", "-b", "main", repo.as_posix()], check=True)  # nosec B603, B607 # liste fixe
    subprocess.run(  # nosec B603, B607 # liste fixe
        ["git", "-C", repo, "config", "user.email", "bot@" + HOST],
        check=True,
    )
    subprocess.run(["git", "-C", repo, "config", "user.name", "bot"], check=True)  # nosec B603, B607 # liste fixe
    note = repo / "note.txt"
    note.write_text("un\n", encoding="utf-8")
    subprocess.run(["git", "-C", repo, "add", "note.txt"], check=True)  # nosec B603, B607 # liste fixe
    subprocess.run(  # nosec B603, B607 # liste fixe
        ["git", "-C", repo, "commit", "-q", "-m", "Premier enregistrement du clone"],
        check=True,
    )
    note.write_text("deux\n", encoding="utf-8")
    subprocess.run(  # nosec B603, B607 # liste fixe
        ["git", "-C", repo, "commit", "-q", "-am", "Second enregistrement du clone"],
        check=True,
    )


def _run_writing(root: Path, base: str) -> tuple[int, str]:
    buffer = io.StringIO()
    with redirect_stdout(buffer):
        code = main_writing(["--mode", "a", "--base", base], root=root)
    return code, buffer.getvalue()


class TestAntiSlopWriting(unittest.TestCase):
    def test_mode_a_blocks_and_signals_exit_zero(self) -> None:
        banned = check_writing("a", _doc("Un texte fluide."), RULES)
        self.assertTrue(any(item.blocks for item in banned))
        self.assertEqual(status_for("a", banned), 1)
        self.assertEqual(check_writing("design", _doc("Un texte fluide."), RULES), ())
        self.assertFalse(_named("termes", check_writing("b", _doc("Un texte fluide."), RULES)))
        claim = check_writing("b", _doc("Le livrable est production-ready."), RULES)
        self.assertTrue(claim)
        self.assertEqual(status_for("b", claim), 0)
        self.assertEqual(status_for("a", check_writing("a", _doc("Texte \U0001F389"), RULES)), 1)
        short = check_writing("a", WritingInput(commits=("Fix bug",)), RULES)
        generic = check_writing("a", WritingInput(commits=("Update file\n",)), RULES)
        merge = check_writing("a", WritingInput(commits=("Merge branch courte\n",)), RULES)
        self.assertEqual(status_for("a", short), 1)
        self.assertEqual(status_for("a", generic), 1)
        self.assertEqual(merge, ())
        split = check_writing("a", _doc("il est important\nde noter"), RULES)
        self.assertTrue(any(item.rule == "termes" and item.blocks for item in split))

    def test_markup_ratio_and_fences_are_signals(self) -> None:
        self.assertEqual(check_writing("a", _doc("Un **seul** gras."), RULES), ())
        self.assertEqual(check_writing("a", _doc("Un **mot**.\n\nUn **autre**."), RULES), ())
        bold = check_writing("a", _doc("Un **mot** et un **autre**."), RULES)
        self.assertTrue(any(item.rule == "gras" and not item.blocks for item in bold))
        self.assertEqual(status_for("a", bold), 0)
        self.assertEqual(status_for("c", bold), 0)
        self.assertFalse(_named("gras", check_writing("b", _doc("Un **mot** et un **autre**."), RULES)))
        self.assertEqual(check_writing("a", _doc("Un — deux — fin."), RULES), ())
        dashes = check_writing("a", _doc("Un — deux — trois — fin."), RULES)
        self.assertTrue(any(item.rule == "cadratin" and not item.blocks for item in dashes))
        self.assertEqual(status_for("b", dashes), 0)
        even = check_writing("a", _doc("# Titre\n\nune\ndeux\ntrois\nquatre\n"), RULES)
        self.assertFalse(_named("ratio", even))
        ratio = check_writing("b", _doc("# Titre\n\nune\ndeux\ntrois\n"), RULES)
        self.assertTrue(any(item.rule == "ratio" and not item.blocks for item in ratio))
        fenced = "Une phrase.\n\n```\n**un** **deux**\n# Un\n# Deux\n# Trois\n— — —\n```\n\nAutre phrase."
        self.assertEqual(check_writing("a", _doc(fenced), RULES), ())
        self.assertEqual(check_writing("c", _doc("Voir `**un** **deux**` et `— — —` ici."), RULES), ())

    def test_only_changed_documents_are_read(self) -> None:
        contents = {
            RULES_FILE: TEXT,
            "docs/note.md": "Un texte fluide.",
            "docs/ancien.md": "Un texte fluide.",
            "README.md": "Une phrase propre.",
            "src/a.py": "x = 1",
        }
        selected = select_documents((RULES_FILE, "README.md", "src/a.py"), contents)
        self.assertEqual(selected, (("README.md", "Une phrase propre."),))
        self.assertFalse(any(item.blocks for item in check_writing("a", WritingInput(documents=selected), RULES)))
        changed = select_documents(("docs/note.md",), contents)
        self.assertTrue(any(item.blocks for item in check_writing("a", WritingInput(documents=changed), RULES)))
        self.assertEqual(select_documents(("src/a.py",), contents), ())


class TestAntiSlopCode(unittest.TestCase):
    def test_recorded_ruff_codes_and_a_yaml_threshold(self) -> None:
        selected = project_select((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
        self.assertEqual(selected, frozenset({"E", "F", "W"}))
        codes = ruff_codes_to_run(selected, RULES)
        self.assertEqual(codes, tuple(item.code for item in RULES.ruff))
        for absent in ("F401", "F841", "E722"):
            self.assertNotIn(absent, codes)
            self.assertEqual(self._hit(absent), ())
        self.assertNotIn("T201", codes)
        self.assertNotIn("T203", codes)
        self.assertTrue(code_is_selected("E722", selected))
        self.assertTrue(code_is_selected("F401", selected))
        self.assertTrue(code_is_selected("F841", selected))
        self.assertFalse(code_is_selected("ERA001", selected))
        limits = {item.code: item.limit for item in RULES.ruff}
        self.assertEqual((limits["C901"], limits["PLR0915"], limits["PLR0912"], limits["PLR0913"]), (10, 50, 12, 6))
        command = ruff_command(("src/a.py",), selected, RULES)
        self.assertIn("lint.mccabe.max-complexity = 10", command)
        self.assertIn("lint.pylint.max-args = 6", command)
        alt = load_rules(TEXT.replace("seuil: 10", "seuil: 4", 1))
        alt_command = ruff_command(("src/a.py",), selected, alt)
        self.assertIn("lint.mccabe.max-complexity = 4", alt_command)
        self.assertNotIn("lint.mccabe.max-complexity = 10", alt_command)

    def test_duplication_window_and_diff_size(self) -> None:
        self.assertFalse(_named("duplication", check_code("a", _copies(6), RULES, (), 12)))
        self.assertFalse(_named("duplication", check_code("a", _copies(10), RULES, (), 1000)))
        blocked = check_code("a", _copies(10), RULES, (), 200)
        self.assertTrue(any(item.rule == "duplication" and item.blocks for item in blocked))
        self.assertEqual(status_for("a", blocked), 1)
        self.assertEqual(check_code("design", _copies(10), RULES, (), 10), ())
        alt = load_rules(TEXT.replace("lignes: 10", "lignes: 4", 1).replace("ratio: 0.03", "ratio: 0.01", 1))
        self.assertEqual((alt.code["duplication"].lines, alt.code["duplication"].ratio), (4, 0.01))
        self.assertFalse(_named("duplication", check_code("a", _copies(4), RULES, (), 100)))
        self.assertTrue(_named("duplication", check_code("a", _copies(4), alt, (), 100)))
        sample = "\n".join(
            [
                "diff --git a/src/a.py b/src/a.py",
                "--- a/src/a.py",
                "+++ b/src/a.py",
                "@@ -1 +1 @@",
                "-ancien",
                "+nouveau",
            ]
        )
        self.assertEqual(diff_churn(sample), 2)
        self.assertEqual(check_code("a", (), RULES, (), 1300), ())
        sized = check_code("a", (), RULES, (), 1301)
        self.assertTrue(any(item.rule == "diff-taille" and item.blocks for item in sized))
        self.assertEqual(status_for("a", sized), 1)
        self.assertEqual(status_for("b", sized), 0)

    def test_a_binary_hunk_does_not_hide_python_lines(self) -> None:
        sample = "\n".join(
            [
                "diff --git a/tests/f.bin b/tests/f.bin",
                "--- /dev/null",
                "+++ b/tests/f.bin",
                "@@ -0,0 +1 @@",
                "+\ufffd\ufffd",
                "diff --git a/src/a.py b/src/a.py",
                "--- /dev/null",
                "+++ b/src/a.py",
                "@@ -0,0 +1 @@",
                "+x = 1",
            ]
        )
        self.assertEqual(parse_added_python(sample), {"src/a.py": frozenset({1})})
        self.assertEqual(diff_churn(sample), 2)

    def test_signals_narrative_notes_and_annotations(self) -> None:
        limit = int(RULES.code["lignes-fichier"].maximum or 0)
        self.assertEqual(check_code("a", (_py("src/long.py", ("x = 1",), limit),), RULES), ())
        signal = check_code("a", (_py("src/long.py", ("x = 1",), limit + 1),), RULES)
        self.assertTrue(any(item.rule == "lignes-fichier" and not item.blocks for item in signal))
        self.assertEqual(status_for("a", signal), 0)
        alt = load_rules(TEXT.replace("    max: 500\n", "    max: 3\n", 1))
        self.assertTrue(_named("lignes-fichier", check_code("a", (_py("src/long.py", ("x = 1",), 4),), alt)))
        for name in RULES.code["fourre-tout"].names:
            named = check_code("c", (_py(f"src/{name}.py", ("x = 1",)),), RULES)
            self.assertTrue(any(item.rule == "fourre-tout" and not item.blocks for item in named))
            self.assertEqual(status_for("b", named), 0)
        for marker in RULES.code["narratif"].terms:
            found = check_code("a", (_py("src/note.py", (marker + " la suite",)),), RULES)
            self.assertTrue(any(item.rule == "narratif" and not item.blocks for item in found))
        old = check_code("b", (_py("src/note.py", ("# maintenant on explique",)),), RULES)
        self.assertFalse(_named("narratif", old))
        note = "# " + "TO" + "DO plus tard"
        self.assertEqual(status_for("a", check_code("a", (_py("src/note.py", (note,)),), RULES)), 1)
        cited = check_code("a", (_py("src/note.py", (note + " #" + "12",)),), RULES)
        self.assertFalse(_named("todo", cited))
        fix = "# " + "FIX" + "ME"
        self.assertTrue(_named("todo", check_code("a", (_py("src/note.py", (fix,)),), RULES)))
        framework = "unit" + "test"
        for name in RULES.code["skip"].names:
            line = framework + "." + name
            found = check_code("a", (_py("tests/test_note.py", (line,)),), RULES)
            self.assertTrue(any(item.rule == "skip" and item.blocks for item in found))
            kept = check_code("a", (_py("src/note.py", (line,)),), RULES)
            self.assertFalse(_named("skip", kept))
        cited_skip = framework + "." + "skip" + " #" + "9"
        self.assertFalse(_named("skip", check_code("a", (_py("tests/test_note.py", (cited_skip,)),), RULES)))
        wide = "valeur: " + "An" + "y"
        bare = "# type: " + "ignore"
        coded = bare + "[" + "attr-defined" + "]"
        loose = check_code("a", (_py("src/note.py", (wide, bare)),), RULES)
        self.assertTrue(any(item.rule == "annotation" and item.blocks for item in loose))
        self.assertFalse(_named("annotation", check_code("a", (_py("src/note.py", (coded,)),), RULES)))

    def test_empty_type_ignore_brackets_block(self) -> None:
        bare = "# type: " + "ignore"
        coded = bare + "[" + "attr-defined" + "]"
        empty = bare + "[" + "]"
        spaced = bare + " " + "[" + "]"
        self.assertFalse(_named("annotation", check_code("a", (_py("src/note.py", (coded,)),), RULES)))
        for blank in (bare, empty, spaced):
            found = check_code("a", (_py("src/note.py", (blank,)),), RULES)
            self.assertTrue(any(item.rule == "annotation" and item.blocks for item in found))

    def test_ruff_hits_follow_recorded_modes(self) -> None:
        pairs = (
            ("T201", "print"),
            ("T203", "print"),
            ("S110", "capture"),
            ("TRY400", "capture"),
            ("BLE001", "capture"),
            ("ANN401", "annotation"),
            ("ERA001", "code-mort"),
            ("C901", "complexite"),
            ("PLR0913", "complexite"),
        )
        for code, rule in pairs:
            found = self._hit(code)
            self.assertTrue(any(item.rule == rule and item.blocks for item in found))
            self.assertEqual(status_for("a", found), 1)
        self.assertEqual(status_for("b", self._hit("T201")), 0)

    def _hit(self, code: str) -> tuple:
        hits = (RuffHit(code=code, path="src/note.py", line=1),)
        return check_code("a", (_py("src/note.py", ("x = 1",)),), RULES, hits)

    def test_base_design_and_dash_reference(self) -> None:
        self.assertEqual(resolve_base(None, "HEAD^"), "HEAD^")
        self.assertEqual(resolve_base("0" * 40, "abc123"), "abc123")
        self.assertEqual(resolve_base("demande-sha", "abc123"), "demande-sha")
        with self.assertRaises(ValueError):
            resolve_base("https://" + HOST + "/org/projet", "HEAD^")
        self.assertTrue(reference_refused("-sortie"))
        with self.assertRaises(ValueError):
            resolve_base("-sortie", "abc123")
        diff = "\n".join(
            ["diff --git a/src/a.py b/src/a.py", "--- a/src/a.py", "+++ b/src/a.py", "@@ -0,0 +4,2 @@", "+une", "+deux"]
        )
        self.assertEqual(parse_added_python(diff), {"src/a.py": frozenset({4, 5})})
        self.assertEqual(parse_added_python("+++ b/notes.md\n@@ -0,0 +1 @@\n+texte"), {})
        self.assertFalse(RULES.design_execute)
        self.assertEqual(RULES.design_applies_to, "interface")
        self.assertEqual(main_writing(["--mode", "design"]), 0)
        self.assertEqual(main_code(["--mode", "design"]), 0)
        before = subprocess.check_output(["git", "status", "--porcelain"], cwd=ROOT)  # nosec B603, B607 # liste fixe
        self.assertEqual(main_writing(["--mode", "a", "--base", "-sortie"]), 2)
        self.assertEqual(main_code(["--mode", "a", "--base", "-sortie"]), 2)
        after = subprocess.check_output(["git", "status", "--porcelain"], cwd=ROOT)  # nosec B603, B607 # liste fixe
        self.assertEqual(before, after)
        self.assertFalse((ROOT / "-sortie").exists())

    def test_shallow_clone_with_a_given_base_is_not_silent(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            source = Path(raw) / "source"
            shallow = Path(raw) / "shallow"
            _commit_pair(source)
            local = "file" + ":" + "//" + source.as_posix()
            subprocess.run(  # nosec B603, B607 # liste fixe
                ["git", "clone", "--depth", "1", local, shallow.as_posix()],
                check=True,
            )
            rules = shallow / "docs"
            rules.mkdir()
            text = (ROOT / RULES_FILE).read_text(encoding="utf-8")
            (rules / "regles-anti-slop.yml").write_text(text, encoding="utf-8")
            missing = subprocess.run(  # nosec B603, B607 # liste fixe
                ["git", "-C", shallow, "rev-parse", "HEAD^"],
                capture_output=True,
                text=True,
            )
            self.assertNotEqual(missing.returncode, 0)
            absent = subprocess.check_output(  # nosec B603, B607 # liste fixe
                ["git", "-C", source, "rev-parse", "HEAD~1"],
                text=True,
            ).strip()
            code, output = _run_writing(shallow, absent)
            self.assertEqual(code, 2)
            self.assertIn("base absente", output)
            present = subprocess.check_output(  # nosec B603, B607 # liste fixe
                ["git", "-C", shallow, "rev-parse", "HEAD"],
                text=True,
            ).strip()
            ready, ready_output = _run_writing(shallow, present)
            self.assertEqual(ready, 0)
            self.assertNotIn("base absente", ready_output)


class TestAntiSlopBoundaries(unittest.TestCase):
    def test_flags_and_sources_stay_in_place(self) -> None:
        self.assertIn("secrets_interdits: true\n", TEXT)
        self.assertIn("ecriture_directe_branche_defaut_interdite: true\n", TEXT)
        self.assertTrue(RULES.secrets_forbidden and RULES.direct_write_forbidden)
        self.assertGreater(len(TEXT.splitlines()), 2)
        policy = (ROOT / "docs" / "politique-autonomie.yml").read_text(encoding="utf-8")
        self.assertIn("auto_merge: false", policy)
        self.assertIn("mission_launch: A0", policy)
        self.assertIn("code: A1", policy)
        self.assertIn("merge: A2", policy)
        for name in ("issue", "approve", "deploy", "policy_change", "scope_change"):
            self.assertIn(f"{name}: A0", policy)
        source = (ROOT / "src" / "brain_core" / "anti_slop.py").read_text(encoding="utf-8")
        workflow = (ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
        for needle in ("gitea", "webhook", "github.com", "://"):
            self.assertNotIn(needle, source)
            self.assertNotIn(needle, workflow)
        self.assertNotIn("vulture", source)
        self.assertIn("vulture_check.py", workflow)
        self.assertIn("anti_slop_ecriture.py", workflow)
        self.assertIn("anti_slop_code.py", workflow)
        self.assertIn("ruff check .", workflow)
        self.assertIn(
            "on:\n"
            "  pull_request:\n"
            "    types:\n"
            "      - opened\n"
            "      - synchronize\n"
            "      - reopened\n"
            "      - edited\n"
            "  push:\n"
            "    branches:\n"
            '      - main\n'
            '      - "**"\n',
            workflow,
        )
        self.assertNotIn("branches-ignore:", workflow)
        self.assertIn("permissions:\n  contents: read\n", workflow)
        self.assertNotIn("contents: write", workflow)
        self.assertIn("jobs:\n  test:\n", workflow)
        self.assertIn("\n        run: mypy\n", workflow)
        self.assertIn("\n        run: pytest\n", workflow)
        self.assertIn("scan_secrets.py", workflow)
        document = (ROOT / "docs" / "regles-anti-slop.md").read_text(encoding="utf-8")
        for title in (
            "## 1. Secrets interdits",
            "## 2. Écriture directe interdite",
            "## 3. Règles déjà pratiquées",
            "## 4. Contrôles dans l'intégration continue",
        ):
            self.assertIn(title, document)
        self.assertIn("secrets_interdits", document)
        self.assertIn("ecriture_directe_branche_defaut_interdite", document)
        self.assertIn("`execute` faux", document)
        self.assertIn("10 lignes", document)
        self.assertIn("1300", document)


if __name__ == "__main__":
    unittest.main()
