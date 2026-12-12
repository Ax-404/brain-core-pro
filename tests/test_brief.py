"""Brief d'issue : lecture exacte, refus avant lancement, journal sans texte."""

from __future__ import annotations

import json
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from brain_core.harnais.brief import ControleFiche, agent_text, controler_fiche, read_brief
from brain_core.contracts import DEFAULT_AUTHORIZED_AUTHOR, MISSION_GO_LABEL
from brain_core.cycle_journal import write_cycle
from brain_core.forge.ports import ForgeIssue
from brain_core.garde import GuardConfig, IssueView, MemoryGuard
from brain_core.lecture import read_once
from brain_core.orchestrateur import Orchestrateur


REPO = "example.invalid/org/projet"
WHEN = datetime(2026, 12, 7, 12, 0, tzinfo=timezone.utc)
TITLE = "TITRE-NE-DOIT-PAS-FUIR"
SECRET = "corps-secret"  # nosec B105 # valeur factice
HOST = "https://example.invalid/secret"
_STORY = (
    "### CRITÈRES D'ACCEPTATION\nun critère\n"
    "### FICHIERS CONCERNÉS\npaquet/exemple.py\n"
    "### HORS PÉRIMÈTRE\nhors de ce lot\n"
    "### TESTS ATTENDUS\npytest du lot"
)
READY = "### OBJECTIF\nfaire\n### FINI QUAND\ntermine\n### JAMAIS\nrien\n" + _STORY
_TITLES = (
    "### OBJECTIF",
    "### FINI QUAND",
    "### JAMAIS",
    "### CRITÈRES D'ACCEPTATION",
    "### FICHIERS CONCERNÉS",
    "### HORS PÉRIMÈTRE",
    "### TESTS ATTENDUS",
)
_TEXTS = (
    "faire",
    "termine",
    "rien",
    "un critère",
    "paquet/exemple.py",
    "hors de ce lot",
    "pytest du lot",
)


def _body(*titles: str, texts: tuple[str, ...] | None = None) -> str:
    chunks: list[str] = []
    values = _TEXTS if texts is None else texts
    for index, title in enumerate(titles):
        chunks.append(title)
        if index < len(values):
            chunks.append(values[index])
    return "\n".join(chunks)


class TestReadBrief(unittest.TestCase):
    def test_a_complete_brief_keeps_the_three_texts(self) -> None:
        body = (
            "avant\n### OBJECTIF\n  faire  \n\n### FINI QUAND\ntermine\n"
            "### JAMAIS\nrien\napres\n"
            f"{_STORY}"
        )
        self.assertEqual(read_brief(body), ("faire", "termine", "rien\napres"))

    def test_each_missing_title_is_incomplete(self) -> None:
        for skipped in range(len(_TITLES)):
            kept = tuple(title for index, title in enumerate(_TITLES) if index != skipped)
            with self.subTest(skipped=skipped):
                self.assertIsNone(read_brief(_body(*kept)))

    def test_an_empty_field_a_wrong_case_a_duplicate_and_no_body_are_incomplete(self) -> None:
        empty_objectif = list(_TEXTS)
        empty_objectif[0] = ""
        blank_fini = list(_TEXTS)
        blank_fini[1] = "  "
        empty_jamais = list(_TEXTS)
        empty_jamais[2] = ""
        cases = (
            _body(*_TITLES, texts=tuple(empty_objectif)),
            _body(*_TITLES, texts=tuple(blank_fini)),
            _body(*_TITLES, texts=tuple(empty_jamais)),
            _body("### objectif", *_TITLES[1:]),
            _body(_TITLES[0], "### Fini quand", *_TITLES[2:]),
            _body("### OBJECTIF ", *_TITLES[1:]),
            _body(_TITLES[2], _TITLES[0], _TITLES[1], *_TITLES[3:]),
            _body(_TITLES[0], _TITLES[0], *_TITLES[1:]),
            "",
            "   ",
        )
        for body in cases:
            with self.subTest(body=body):
                self.assertIsNone(read_brief(body))
                self.assertIsNone(agent_text(body))

    def test_the_agent_text_starts_with_oui_chef_and_omits_the_title(self) -> None:
        text = agent_text(READY)
        self.assertEqual(text, agent_text(READY))
        self.assertIsNotNone(text)
        assert text is not None  # nosec B101 # assertion de test
        self.assertTrue(text.startswith("Oui chef\n"))
        self.assertIn("Reformule l'objectif, le critère de fin et les interdits avant de coder.", text)
        self.assertIn("### OBJECTIF\nfaire\n", text)
        self.assertIn("### FINI QUAND\ntermine\n", text)
        _avant, separateur, apres = text.partition("### JAMAIS\n")
        attendu = "\n".join(
            f"{titre}\n{valeur}" for titre, valeur in zip(_TITLES[2:], _TEXTS[2:])
        )
        self.assertEqual(f"{separateur}{apres}", attendu)
        self.assertNotIn(TITLE, text)


class TestControlerFiche(unittest.TestCase):
    def test_nominal_and_replay(self) -> None:
        first = controler_fiche(READY)
        second = controler_fiche(READY)
        self.assertIsInstance(first, ControleFiche)
        self.assertEqual((first.accepte, first.motif, first.champ), (True, "", ""))
        self.assertEqual((first.accepte, first.motif, first.champ), (second.accepte, second.motif, second.champ))

    def test_missing_story_field_names_the_gap(self) -> None:
        body = "### OBJECTIF\nfaire\n### FINI QUAND\ntermine\n### JAMAIS\nrien\n"
        result = controler_fiche(body)
        self.assertEqual(
            (result.accepte, result.motif, result.champ),
            (False, "brief_incomplet", "critères d'acceptation"),
        )
        self.assertIsNone(read_brief(body))

    def test_typographic_titles_pass(self) -> None:
        body = (
            "### OBJECTIF\nfaire\n### FINI QUAND\ntermine\n### JAMAIS\nrien\n"
            "### \u201cCRIT\u00c8RES D\u2019ACCEPTATION\u201d\nun critère\n"
            "### \u2018FICHIERS CONCERN\u00c9S\u2019\npaquet/exemple.py\n"
            "### \u201cHORS P\u00c9RIM\u00c8TRE\u201d\nhors de ce lot\n"
            "### \u201cTESTS ATTENDUS\u201d\npytest du lot"
        )
        result = controler_fiche(body)
        self.assertEqual((result.accepte, result.motif, result.champ), (True, "", ""))
        self.assertEqual(read_brief(body), ("faire", "termine", "rien"))

    def test_guillemets_are_not_normalized(self) -> None:
        body = (
            "### OBJECTIF\nfaire\n### FINI QUAND\ntermine\n### JAMAIS\nrien\n"
            "### \u00abCRIT\u00c8RES D'ACCEPTATION\u00bb\nun critère\n"
            "### FICHIERS CONCERN\u00c9S\npaquet/exemple.py\n"
            "### HORS P\u00c9RIM\u00c8TRE\nhors de ce lot\n"
            "### TESTS ATTENDUS\npytest du lot"
        )
        result = controler_fiche(body)
        self.assertEqual(
            (result.accepte, result.motif, result.champ),
            (False, "brief_incomplet", "critères d'acceptation"),
        )

    def test_absent_and_unreadable_paths(self) -> None:
        missing = Path(tempfile.gettempdir()) / "j1c-fiche-absente-unit.md"
        self.assertFalse(missing.exists())
        absent = controler_fiche(missing)
        self.assertEqual((absent.accepte, absent.motif, absent.champ), (False, "fiche_absente", ""))
        with tempfile.TemporaryDirectory() as folder:
            directory = Path(folder)
            unreadable = controler_fiche(directory)
            self.assertEqual(
                (unreadable.accepte, unreadable.motif, unreadable.champ),
                (False, "fiche_illisible", ""),
            )
        with tempfile.NamedTemporaryFile(suffix=".bin", delete=False) as handle:
            handle.write(b"\xff\xfe")
            path = Path(handle.name)
        try:
            broken = controler_fiche(path)
            self.assertEqual((broken.accepte, broken.motif, broken.champ), (False, "fiche_illisible", ""))
        finally:
            path.unlink(missing_ok=True)


class TestRefusal(unittest.TestCase):
    def test_an_incomplete_brief_is_traced_and_not_launched(self) -> None:
        guard = MemoryGuard()
        decision = guard.claim(
            repository=REPO,
            issue_number=4,
            view=IssueView(title=TITLE, body=f"{SECRET}\n{HOST}", state="open", labels=(MISSION_GO_LABEL,)),
            now=WHEN,
            attempt="incomplet",
        )
        self.assertEqual(decision.outcome, "refused")
        self.assertEqual(decision.reason, "brief_incomplet")
        self.assertEqual(guard.records[0].reason, "brief_incomplet")
        self.assertEqual(len(guard.records), 1)

    def test_the_ceiling_and_the_delay_still_win(self) -> None:
        guard = MemoryGuard(GuardConfig(daily_cap=1))
        opened = guard.claim(
            repository=REPO,
            issue_number=2,
            view=IssueView(title="Titre", body=READY, state="open", labels=(MISSION_GO_LABEL,)),
            now=WHEN,
            attempt="premier",
        )
        self.assertEqual(opened.reason, "premier")
        stopped = guard.claim(
            repository=REPO,
            issue_number=3,
            view=IssueView(title=TITLE, body="", state="open", labels=(MISSION_GO_LABEL,)),
            now=WHEN,
            attempt="plafond",
        )
        self.assertEqual(stopped.reason, "plafond_journalier")
        delayed = MemoryGuard()
        delayed.claim(
            repository=REPO,
            issue_number=5,
            view=IssueView(title="Titre", body=READY, state="open", labels=(MISSION_GO_LABEL,)),
            now=WHEN,
            attempt="base",
        )
        early = delayed.claim(
            repository=REPO,
            issue_number=5,
            view=IssueView(
                title=TITLE,
                body="",
                state="open",
                labels=(MISSION_GO_LABEL,),
                actors=((DEFAULT_AUTHORIZED_AUTHOR, WHEN + timedelta(seconds=1)),),
            ),
            now=WHEN + timedelta(seconds=10),
            attempt="trop-tot",
        )
        self.assertEqual(early.reason, "delai_non_ecoule")

    def test_the_journal_names_the_reason_and_hides_the_text(self) -> None:
        issue = ForgeIssue(
            number=4,
            title=TITLE,
            body=f"### OBJECTIF\n{SECRET} {HOST}\n### FINI QUAND\n\n### JAMAIS\nrien",
            author=DEFAULT_AUTHORIZED_AUTHOR,
            state="open",
            labels=(MISSION_GO_LABEL,),
        )

        class _Forge:
            def list_issues(self, *, state: str = "open", labels: object = None) -> list[ForgeIssue]:
                del state, labels
                return [issue]

            def get_issue(self, number: int) -> ForgeIssue:
                del number
                return issue

        cycle = read_once(_Forge(), repository=REPO, clock=lambda: WHEN)
        guard = MemoryGuard()
        guard.claim(
            repository=REPO,
            issue_number=4,
            view=IssueView(title=TITLE, body=issue.body, state="open", labels=(MISSION_GO_LABEL,)),
            now=WHEN,
            attempt="journal",
        )
        with self.assertLogs("brain_core.cycle_journal", level="INFO") as captured:
            write_cycle(repository=REPO, cycle=cycle, tick=None, notes=guard.take_notes())
        text = "\n".join(captured.output)
        row = json.loads(captured.output[0][captured.output[0].index("{") :])
        self.assertEqual(row["decision"], "refuse")
        self.assertEqual(row["reason"], "brief_incomplet")
        self.assertNotIn(TITLE, text)
        self.assertNotIn(SECRET, text)
        self.assertNotIn(HOST, text)

    def test_the_command_does_not_write_to_the_forge(self) -> None:
        writes: list[str] = []

        class _Forge:
            def list_issues(self, *, state: str = "open", labels: object = None) -> list[ForgeIssue]:
                del state, labels
                return [
                    ForgeIssue(
                        number=4,
                        title=TITLE,
                        body="",
                        author=DEFAULT_AUTHORIZED_AUTHOR,
                        state="open",
                        labels=(MISSION_GO_LABEL,),
                    )
                ]

            def get_issue(self, number: int) -> ForgeIssue:
                del number
                return self.list_issues()[0]

            def add_comment(self, number: int, body: str) -> None:
                del number, body
                writes.append("comment")

            def set_labels(self, number: int, labels: tuple[str, ...]) -> None:
                del number, labels
                writes.append("labels")

        class _Adapter:
            def __init__(self) -> None:
                self.calls = 0

            def execute(self, request: object) -> object:
                del request
                self.calls += 1
                raise AssertionError("lancement")

        adapter = _Adapter()
        orchestrateur = Orchestrateur(
            repository=REPO,
            forge=_Forge(),
            adapter=adapter,
            clock=lambda: WHEN,
        )
        guard = MemoryGuard()
        orchestrateur.use_launch_guard(guard.claim)
        result = orchestrateur.tick()
        self.assertEqual(writes, [])
        self.assertEqual(adapter.calls, 0)
        self.assertIsNone(result.execution)
        self.assertIsNone(result.active)
        self.assertEqual(guard.records[0].reason, "brief_incomplet")
