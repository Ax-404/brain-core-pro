"""Contrôle du diff : zones et tests d'acceptation verrouillés, hors réseau."""

from __future__ import annotations

import io
import os
import subprocess  # nosec B404 # liste fixe
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

from brain_core.contracts import (
    DEFAULT_AUTHORIZED_AUTHOR,
    MISSION_GO_LABEL,
    InvalidContractError,
    IssueRef,
    IssueSnapshot,
    acceptance_directory,
    evaluate_mission,
)
from brain_core.diff_control import (
    CONFIG_ZONES,
    QUIET_MARK,
    REVIEW_MARK,
    Change,
    assemble,
    declared_acceptance_paths,
    governance_list_trusted,
    load_zone_motifs,
    lock_report,
    main,
    render_lock,
    render_zones,
    write_step_summary,
    zone_report,
)
from brain_core.gouvernance_liste import load_governance_paths, path_is_governance


ROOT = Path(__file__).resolve().parents[1]
HOST = "example.invalid"
LOCKED = "tests/acceptance/8/"
SIBLING = "tests/acceptance/9/"
READER = "src/brain_core/lecture/reader.py"
MIGRATION = "src/brain_core/persistence/sql/0001_initial_schema.up.sql"
AUTHOR = "src/brain_core/forge/author.py"
PLAN = "docs/plan-securite-machine.md"
WORKFLOW = ".github/workflows/ci.yml"
GOUV_FILE = "docs/gouvernance.yml"
TRUSTED = (GOUV_FILE, ".github/workflows/")


def _motifs(**updates: tuple[str, ...]) -> dict[str, tuple[str, ...]]:
    motifs = {zone: (f"src/absent/{zone}/",) for zone in CONFIG_ZONES}
    motifs.update(updates)
    return motifs


def _repo_motifs() -> dict[str, tuple[str, ...]]:
    motifs = load_zone_motifs((ROOT / "docs" / "zones-diff.yml").read_text(encoding="utf-8"))
    if motifs is None:
        raise AssertionError("motifs illisibles")
    return motifs


def _governance() -> tuple[str, ...]:
    listed = load_governance_paths()
    if listed is None:
        raise AssertionError("liste illisible")
    return listed


def _change(
    path: str,
    kind: str = "modified",
    lines: tuple[str, ...] = (),
    previous: str | None = None,
) -> Change:
    return Change(path, kind, lines, previous)


class TestAcceptanceDeclaration(unittest.TestCase):
    def test_a_mission_declares_its_acceptance_directory(self) -> None:
        decision = evaluate_mission(
            IssueSnapshot(
                ref=IssueRef(repository="example.invalid/org/projet", number=10),
                title="Mission exemple",
                body="Description publique.",
                author=DEFAULT_AUTHORIZED_AUTHOR,
                labels=(MISSION_GO_LABEL,),
            )
        )
        self.assertIsNotNone(decision.mission)
        mission = decision.mission
        if mission is None:
            self.fail("mission absente")
        self.assertEqual(mission.acceptance_path, "tests/acceptance/10/")
        self.assertEqual(acceptance_directory("10"), "tests/acceptance/10/")

    def test_an_unsafe_mission_id_is_rejected(self) -> None:
        for mission_id in ("", "..", "a/b", "12/../x", "a b", "."):
            with self.subTest(mission_id=mission_id):
                with self.assertRaises(InvalidContractError):
                    acceptance_directory(mission_id)

    def test_declared_paths_come_from_the_base_tree(self) -> None:
        declared = declared_acceptance_paths(("tests/acceptance/4", "", "tests/acceptance/4/"))
        self.assertEqual(declared, ("tests/acceptance/4/", "tests/acceptance/4/"))
        self.assertIsNone(declared_acceptance_paths(("tests/acceptance/../x",)))
        self.assertIsNone(declared_acceptance_paths(("tests/acceptance/a/b",)))


class TestLockedTests(unittest.TestCase):
    def _report(self, changes: tuple[Change, ...], governance: tuple[str, ...] | None) -> object:
        return lock_report(changes, (LOCKED, SIBLING), governance)

    def test_a_modified_locked_test_is_blocked(self) -> None:
        report = lock_report((_change(LOCKED + "test_fini.py"),), (LOCKED,), ())
        if report is None:
            self.fail("rapport absent")
        self.assertEqual(report.blocked, (LOCKED + "test_fini.py",))
        self.assertEqual(report.excepted, ())
        self.assertIn("tests verrouillés modifiés", render_lock(report))

    def test_an_added_locked_test_is_blocked(self) -> None:
        report = lock_report((_change(LOCKED + "test_extra.py", "added"),), (LOCKED,), ())
        if report is None:
            self.fail("rapport absent")
        self.assertEqual(report.blocked, (LOCKED + "test_extra.py",))

    def test_a_deleted_locked_test_is_blocked(self) -> None:
        report = lock_report((_change(LOCKED + "test_fini.py", "deleted"),), (LOCKED,), ())
        if report is None:
            self.fail("rapport absent")
        self.assertEqual(report.blocked, (LOCKED + "test_fini.py",))

    def test_a_rename_out_of_a_locked_directory_is_blocked(self) -> None:
        report = lock_report(
            (_change(READER, "renamed", previous=LOCKED + "test_fini.py"),),
            (LOCKED,),
            (),
        )
        if report is None:
            self.fail("rapport absent")
        self.assertEqual(report.blocked, (LOCKED + "test_fini.py",))

    def test_a_new_acceptance_directory_is_not_locked_yet(self) -> None:
        report = lock_report((_change("tests/acceptance/3/test_fini.py", "added"),), (LOCKED,), ())
        if report is None:
            self.fail("rapport absent")
        self.assertEqual(report.blocked, ())
        self.assertIn("tests verrouillés intacts", render_lock(report))

    def test_a_longer_mission_id_is_not_the_shorter_directory(self) -> None:
        report = lock_report((_change("tests/acceptance/123/test_fini.py"),), ("tests/acceptance/12/",), ())
        if report is None:
            self.fail("rapport absent")
        self.assertEqual(report.blocked, ())

    def test_the_governance_path_is_the_only_exception(self) -> None:
        report = self._report(
            (
                _change(SIBLING + "test_fini.py"),
                _change(LOCKED + "test_fini.py"),
            ),
            (*TRUSTED, SIBLING),
        )
        if not isinstance(report, type(lock_report((), (), TRUSTED))):
            self.fail("rapport absent")
        self.assertEqual(report.blocked, (LOCKED + "test_fini.py",))
        self.assertEqual(report.excepted, (SIBLING + "test_fini.py",))
        text = render_lock(report)
        self.assertIn("tests verrouillés modifiés", text)
        self.assertNotIn("exception", text)

    def test_an_excepted_path_stays_intact(self) -> None:
        report = lock_report(
            (_change(SIBLING + "test_fini.py"),),
            (SIBLING,),
            (*TRUSTED, SIBLING),
        )
        if report is None:
            self.fail("rapport absent")
        self.assertEqual(report.blocked, ())
        self.assertEqual(report.excepted, (SIBLING + "test_fini.py",))
        self.assertIn("exception", render_lock(report))

    def test_an_unreadable_governance_list_fails_closed(self) -> None:
        self.assertIsNone(lock_report((_change(LOCKED + "test_fini.py"),), (LOCKED,), None))

    def test_an_untrusted_list_does_not_grant_the_exception(self) -> None:
        report = lock_report((_change(SIBLING + "test_fini.py"),), (SIBLING,), (SIBLING,))
        if report is None:
            self.fail("rapport absent")
        self.assertFalse(governance_list_trusted((SIBLING,)))
        self.assertEqual(report.blocked, (SIBLING + "test_fini.py",))
        self.assertEqual(report.excepted, ())


class TestZones(unittest.TestCase):
    def test_a_migration_file_is_detected(self) -> None:
        report = zone_report((_change(MIGRATION),), _repo_motifs(), _governance())
        if report is None:
            self.fail("rapport absent")
        text = render_zones(report)
        self.assertIn(REVIEW_MARK, text)
        self.assertIn("migrations", text)
        self.assertIn(MIGRATION, text)
        self.assertNotIn("gouvernance", text)

    def test_an_unrelated_file_is_not_detected(self) -> None:
        report = zone_report((_change(READER, lines=("total = 1",)),), _repo_motifs(), _governance())
        if report is None:
            self.fail("rapport absent")
        self.assertEqual(report.hits, ())
        self.assertEqual(render_zones(report), QUIET_MARK + "\n")
        self.assertNotIn(REVIEW_MARK, render_zones(report))

    def test_hunk_text_is_detected_and_a_plain_line_is_not(self) -> None:
        motifs = _motifs(argent=("src/brain_core/paiement/", "hunk:montant_centimes"))
        hit = zone_report((_change(READER, lines=("total = montant_centimes",)),), motifs, TRUSTED)
        missed = zone_report((_change(READER, lines=("total = 1",)),), motifs, TRUSTED)
        if hit is None or missed is None:
            self.fail("rapport absent")
        self.assertEqual(tuple(item.zone for item in hit.hits), ("argent",))
        self.assertEqual(hit.hits[0].path, READER)
        self.assertEqual(missed.hits, ())

    def test_a_removed_hunk_line_is_detected(self) -> None:
        motifs = _motifs(argent=("hunk:montant_centimes",))
        report = zone_report((_change(READER, "deleted", ("montant_centimes",)),), motifs, TRUSTED)
        if report is None:
            self.fail("rapport absent")
        self.assertEqual(tuple(item.zone for item in report.hits), ("argent",))

    def test_an_empty_list_marks_governance_like_qualify_demand(self) -> None:
        self.assertFalse(governance_list_trusted(()))
        self.assertFalse(governance_list_trusted(None))
        report = zone_report((_change(WORKFLOW), _change(GOUV_FILE)), _repo_motifs(), ())
        if report is None:
            self.fail("rapport absent")
        zones = {item.zone for item in report.hits}
        paths = {item.path for item in report.hits if item.zone == "gouvernance"}
        self.assertEqual(zones, {"gouvernance"})
        self.assertEqual(paths, {WORKFLOW, GOUV_FILE})
        text = render_zones(report)
        self.assertIn(REVIEW_MARK, text)
        self.assertNotIn(QUIET_MARK, text)
        unread = zone_report((_change(WORKFLOW),), _repo_motifs(), None)
        if unread is None:
            self.fail("rapport absent")
        self.assertEqual(tuple(item.zone for item in unread.hits), ("gouvernance",))
        self.assertEqual(unread.hits[0].path, WORKFLOW)

    def test_a_list_that_drops_critical_paths_marks_governance(self) -> None:
        weakened = ("docs/faits-durables.md", "scripts/ci/")
        self.assertFalse(governance_list_trusted(weakened))
        report = zone_report(
            (_change(GOUV_FILE), _change(WORKFLOW), _change(READER)),
            _repo_motifs(),
            weakened,
        )
        if report is None:
            self.fail("rapport absent")
        paths = {item.path for item in report.hits if item.zone == "gouvernance"}
        self.assertEqual(paths, {GOUV_FILE, WORKFLOW, READER})
        self.assertIn(REVIEW_MARK, render_zones(report))
        self.assertNotEqual(render_zones(report), QUIET_MARK + "\n")
        kept = (*TRUSTED, "docs/faits-durables.md")
        self.assertTrue(governance_list_trusted(kept))
        quiet = zone_report((_change(READER),), _repo_motifs(), kept)
        if quiet is None:
            self.fail("rapport absent")
        self.assertEqual(quiet.hits, ())

    def test_author_is_security_and_governance(self) -> None:
        report = zone_report((_change(AUTHOR),), _repo_motifs(), _governance())
        if report is None:
            self.fail("rapport absent")
        zones = tuple(item.zone for item in report.hits)
        self.assertEqual(zones, ("secu_auth", "gouvernance"))
        text = render_zones(report)
        self.assertIn("sécu/auth", text)
        self.assertIn("gouvernance", text)
        self.assertIn(AUTHOR, text)

    def test_governance_zone_uses_the_unique_list(self) -> None:
        motifs = _repo_motifs()
        self.assertNotIn(PLAN, tuple(item for items in motifs.values() for item in items))
        self.assertNotIn("gouvernance", motifs)
        report = zone_report((_change(PLAN),), motifs, _governance())
        if report is None:
            self.fail("rapport absent")
        self.assertEqual(tuple(item.zone for item in report.hits), ("gouvernance",))
        self.assertTrue(path_is_governance("docs/zones-diff.yml"))
        self.assertTrue(path_is_governance("src/brain_core/diff_control.py"))

    def test_a_copied_governance_zone_is_rejected(self) -> None:
        text = (ROOT / "docs" / "zones-diff.yml").read_text(encoding="utf-8")
        self.assertIsNone(load_zone_motifs(text + "  gouvernance:\n    - docs/faits-durables.md\n"))
        self.assertNotIn("docs/faits-durables.md", text)
        for motif in _repo_motifs().values():
            for item in motif:
                if item.endswith("/") or item.startswith("hunk:") or "*" in item:
                    continue
                self.assertTrue((ROOT / item).is_file(), msg=item)

    def test_summary_is_written_only_for_a_local_path(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            target = str(Path(tmp) / "resume.txt")
            write_step_summary(REVIEW_MARK + "\n", target)
            self.assertEqual(Path(target).read_text(encoding="utf-8"), REVIEW_MARK + "\n")
        missing = Path(tempfile.gettempdir()) / "resume-non-ecrit.txt"
        if missing.exists():
            missing.unlink()
        write_step_summary(REVIEW_MARK + "\n", "https://" + HOST + "/resume")
        self.assertFalse(missing.exists())


class TestDiffParse(unittest.TestCase):
    def test_a_deleted_locked_file_keeps_the_removed_line(self) -> None:
        status = "D\ttests/acceptance/4/test_fini.py\n"
        unified = (
            "diff --git a/tests/acceptance/4/test_fini.py b/tests/acceptance/4/test_fini.py\n"
            "--- a/tests/acceptance/4/test_fini.py\n"
            "+++ /dev/null\n"
            "@@ -1 +0,0 @@\n"
            "-assert ok\n"
        )
        changes = assemble(status, unified)
        if changes is None:
            self.fail("diff illisible")
        self.assertEqual(changes[0].kind, "deleted")
        self.assertEqual(changes[0].path, "tests/acceptance/4/test_fini.py")
        self.assertEqual(changes[0].lines, ("assert ok",))
        report = lock_report(changes, ("tests/acceptance/4/",), ())
        if report is None:
            self.fail("rapport absent")
        self.assertEqual(report.blocked, ("tests/acceptance/4/test_fini.py",))

class TestCommand(unittest.TestCase):
    def test_a_url_base_is_refused(self) -> None:
        code, output = _capture(["zones", "--base", "https://" + HOST + "/diff"], ROOT)
        self.assertEqual(code, 2)
        self.assertIn("référence refusée", output)
        self.assertNotIn(HOST, output)

    def test_cli_blocks_a_locked_test_and_asks_nothing_without_a_zone(self) -> None:
        previous = os.environ.pop("DIFF_CONTROL_BASE", None)
        try:
            with tempfile.TemporaryDirectory() as tmp:
                repo = Path(tmp)
                _git_repo(repo)
                code, output = _capture(["verrou"], repo)
                self.assertEqual(code, 1, msg=output)
                self.assertIn("tests verrouillés modifiés", output)
                self.assertIn("tests/acceptance/3/test_fini.py", output)
                quiet, zones = _capture(["zones"], repo)
                self.assertEqual(quiet, 0, msg=zones)
                self.assertEqual(zones, QUIET_MARK + "\n")
                self.assertNotIn(REVIEW_MARK, zones)
        finally:
            if previous is not None:
                os.environ["DIFF_CONTROL_BASE"] = previous


    def test_binary_modified_under_existing_acceptance_is_blocked(self) -> None:
        previous = os.environ.pop("DIFF_CONTROL_BASE", None)
        try:
            with tempfile.TemporaryDirectory() as tmp:
                repo = Path(tmp)
                locked = _git_repo_with_binary(repo)
                locked.write_bytes(b"\xff\xfe\x01")
                _commit(repo, "modifier le binaire verrouillé", add=True)
                code, output = _capture(["verrou"], repo)
                self.assertEqual(code, 1, msg=output)
                self.assertIn("tests verrouillés modifiés", output)
                self.assertIn("tests/acceptance/3/fiche.bin", output)
        finally:
            if previous is not None:
                os.environ["DIFF_CONTROL_BASE"] = previous

    def test_binary_added_under_existing_acceptance_is_blocked(self) -> None:
        previous = os.environ.pop("DIFF_CONTROL_BASE", None)
        try:
            with tempfile.TemporaryDirectory() as tmp:
                repo = Path(tmp)
                locked = _git_repo_with_binary(repo)
                (locked.parent / "autre.bin").write_bytes(b"\xff\xfe\xfa")
                _commit(repo, "ajouter un binaire verrouillé", add=True)
                code, output = _capture(["verrou"], repo)
                self.assertEqual(code, 1, msg=output)
                self.assertIn("tests verrouillés modifiés", output)
                self.assertIn("tests/acceptance/3/autre.bin", output)
        finally:
            if previous is not None:
                os.environ["DIFF_CONTROL_BASE"] = previous

    def test_binary_deleted_under_existing_acceptance_is_blocked(self) -> None:
        previous = os.environ.pop("DIFF_CONTROL_BASE", None)
        try:
            with tempfile.TemporaryDirectory() as tmp:
                repo = Path(tmp)
                locked = _git_repo_with_binary(repo)
                locked.unlink()
                _commit(repo, "supprimer le binaire verrouillé", add=True)
                code, output = _capture(["verrou"], repo)
                self.assertEqual(code, 1, msg=output)
                self.assertIn("tests verrouillés modifiés", output)
                self.assertIn("tests/acceptance/3/fiche.bin", output)
        finally:
            if previous is not None:
                os.environ["DIFF_CONTROL_BASE"] = previous

    def test_binary_in_new_acceptance_directory_passes(self) -> None:
        previous = os.environ.pop("DIFF_CONTROL_BASE", None)
        try:
            with tempfile.TemporaryDirectory() as tmp:
                repo = Path(tmp)
                _git_repo_with_binary(repo)
                fresh = repo / "tests" / "acceptance" / "j1cneuf"
                fresh.mkdir(parents=True)
                (fresh / "fiche.bin").write_bytes(b"\xff\xfe\xfa")
                _commit(repo, "ajouter une mission neuve binaire", add=True)
                code, output = _capture(["verrou"], repo)
                self.assertEqual(code, 0, msg=output)
                self.assertIn("tests verrouillés intacts", output)
        finally:
            if previous is not None:
                os.environ["DIFF_CONTROL_BASE"] = previous

    def test_zones_keeps_hunk_motifs_when_a_binary_is_present(self) -> None:
        previous = os.environ.pop("DIFF_CONTROL_BASE", None)
        try:
            with tempfile.TemporaryDirectory() as tmp:
                repo = Path(tmp)
                _init_repo(repo)
                (repo / "docs" / "zones-diff.yml").write_text(
                    "zones:\n"
                    "  argent:\n"
                    "    - hunk:montant_centimes\n"
                    "  donnees_perso:\n"
                    "    - src/brain_core/donnees_perso/\n"
                    "  secu_auth:\n"
                    "    - src/brain_core/garde.py\n"
                    "  migrations:\n"
                    "    - src/brain_core/persistence/sql/\n"
                    "  publication_externe:\n"
                    "    - src/brain_core/recette.py\n",
                    encoding="utf-8",
                )
                note = repo / "src" / "note.py"
                note.parent.mkdir(parents=True)
                note.write_text("valeur = 1\n", encoding="utf-8")
                _commit(repo, "base texte", add=True)
                (repo / "binary.bin").write_bytes(b"\xff\xfe\xfa")
                note.write_text("valeur = montant_centimes\n", encoding="utf-8")
                _commit(repo, "binaire et motif hunk", add=True)
                code, output = _capture(["zones"], repo)
                self.assertEqual(code, 0, msg=output)
                self.assertIn(REVIEW_MARK, output)
                self.assertIn("argent", output)
                self.assertIn("src/note.py", output)
        finally:
            if previous is not None:
                os.environ["DIFF_CONTROL_BASE"] = previous



def _capture(args: list[str], root: Path) -> tuple[int, str]:
    buffer = io.StringIO()
    with redirect_stdout(buffer):
        code = main(args, root=root)
    return code, buffer.getvalue()


def _git_repo(repo: Path) -> None:
    _init_repo(repo)
    locked = repo / "tests" / "acceptance" / "3"
    locked.mkdir(parents=True)
    target = locked / "test_fini.py"
    target.write_text("def test_fini() -> None:\n    valeur = 1\n", encoding="utf-8")
    _commit(repo, "Ajouter un test d'acceptation", add=True)
    target.write_text("def test_fini() -> None:\n    valeur = 2\n", encoding="utf-8")
    _commit(repo, "Modifier un test d'acceptation", add=True)


def _git_repo_with_binary(repo: Path) -> Path:
    _init_repo(repo)
    locked = repo / "tests" / "acceptance" / "3"
    locked.mkdir(parents=True)
    (locked / "test_fini.py").write_text("def test_fini() -> None:\n    pass\n", encoding="utf-8")
    binary = locked / "fiche.bin"
    binary.write_bytes(b"\xff\xfe\xfa")
    _commit(repo, "base avec binaire d'acceptation", add=True)
    return binary


def _init_repo(repo: Path) -> None:
    subprocess.run(["git", "init", "-q", "-b", "main", repo.as_posix()], check=True)  # nosec B603, B607 # liste fixe
    subprocess.run(  # nosec B603, B607 # liste fixe
        ["git", "-C", repo, "config", "user.email", "bot@" + HOST],
        check=True,
    )
    subprocess.run(["git", "-C", repo, "config", "user.name", "bot"], check=True)  # nosec B603, B607 # liste fixe
    docs = repo / "docs"
    docs.mkdir()
    (docs / "zones-diff.yml").write_text(
        (ROOT / "docs" / "zones-diff.yml").read_text(encoding="utf-8"),
        encoding="utf-8",
    )


def _commit(repo: Path, message: str, *, add: bool = False) -> None:
    if add:
        subprocess.run(["git", "-C", repo, "add", "-A"], check=True)  # nosec B603, B607 # liste fixe
        command = ["git", "-C", repo, "commit", "-q", "-m", message]
    else:
        command = ["git", "-C", repo, "commit", "-q", "-am", message]
    subprocess.run(command, check=True)  # nosec B603, B607 # liste fixe


if __name__ == "__main__":
    unittest.main()
