"""Acceptation M1 : Brainiac auteur, identités non humaines et mission-go par palier.

Contrat avant code. ``_REPO`` vise la racine du dépôt
(``Path(__file__).resolve().parents[3]``). Données factices, unittest
``self.assert*``, pas d'``assert`` nu, pas de réseau ni de secret.

Identités non humaines partagées par ``garde.human_event`` et
``corrections.human_actor`` : le service, les logins en ``[bot]``,
``cursor-agent`` et le login GitHub prévu de Brainiac. Une action
Brainiac ne compte pas comme humaine et ne remet pas à zéro le compteur
de corrections (``CEILING`` inchangé). Commentaire ou changement humain
postérieur : remise à zéro inchangée ; commit, bot, ``cursor-agent`` :
pas de remise à zéro.

Trois rôles distincts : agent codeur (forge), Brainiac (application
GitHub prévue, constante sans secret), Agent Git CI (acteur de fusion).

``authorized_authors`` accepte Axel et le login prévu Brainiac.
``brain/mission-go`` : seul Axel aux paliers effectifs A0 et A1 ;
Brainiac seulement en A2 et A3. Aucune étiquette posée sur une forge.
"""

from __future__ import annotations

import ast
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from brain_core.autonomy.levels import AutonomyLevel
from brain_core.autonomy.mission import evaluate_mission_launch
from brain_core.contracts import (
    DEFAULT_AUTHORIZED_AUTHOR,
    MISSION_GO_LABEL,
    IssueRef,
    IssueSnapshot,
    MissionStatus,
    evaluate_mission,
)
from brain_core.corrections import (
    CEILING,
    CorrectionRequest,
    CorrectionSignal,
    MemoryCorrectionLedger,
    resets,
)
from brain_core.garde import IssueView, human_event


_REPO = Path(__file__).resolve().parents[3]
_GARDE = _REPO / "src" / "brain_core" / "garde.py"
_CORRECTIONS = _REPO / "src" / "brain_core" / "corrections.py"
_IDENTITIES = _REPO / "src" / "brain_core" / "identities.py"
_MISSION_CONTRACT = _REPO / "src" / "brain_core" / "contracts" / "mission.py"
_MISSION_LAUNCH = _REPO / "src" / "brain_core" / "autonomy" / "mission.py"
_ORCHESTRATEUR = _REPO / "src" / "brain_core" / ".." / ".." / ".." / "docs" / "orchestrateur.md"
_ORCHESTRATEUR = _REPO / "docs" / "orchestrateur.md"
_DEPOT = "example.invalid/org/projet"
_QUAND = datetime(2026, 12, 10, 9, 0, tzinfo=timezone.utc)
_AXE = DEFAULT_AUTHORIZED_AUTHOR


def _issue(
    *,
    author: str = _AXE,
    mission_go_actor: str | None = _AXE,
    effective: AutonomyLevel = AutonomyLevel.A0,
) -> IssueSnapshot:
    return IssueSnapshot(
        ref=IssueRef(repository=_DEPOT, number=7),
        title="Mission factice",
        body="corps factice",
        author=author,
        state="open",
        labels=(MISSION_GO_LABEL,),
        mission_go_actor=mission_go_actor,
        effective_autonomy=effective,
    )


class TestM1BrainiacAuteurAcceptance(unittest.TestCase):
    def test_repo_paths_and_ceiling_unchanged(self) -> None:
        self.assertTrue(_REPO.is_dir())
        self.assertTrue((_REPO / "src" / "brain_core").is_dir())
        self.assertEqual(CEILING, 2)

    def test_identities_module_and_three_distinct_roles(self) -> None:
        from brain_core import identities

        self.assertTrue(_IDENTITIES.is_file())
        for name in (
            "BRAINIAC_GITHUB_APP_LOGIN",
            "CODER_FORGE_LOGIN",
            "AGENT_GIT_CI_ACTOR",
            "NON_HUMAN_FORGE_LOGINS",
            "is_non_human_forge_login",
        ):
            self.assertTrue(hasattr(identities, name), msg=name)
        self.assertIsInstance(identities.NON_HUMAN_FORGE_LOGINS, frozenset)
        logins = {
            identities.CODER_FORGE_LOGIN,
            identities.BRAINIAC_GITHUB_APP_LOGIN,
            identities.AGENT_GIT_CI_ACTOR,
        }
        self.assertEqual(len(logins), 3)
        self.assertNotIn("://", identities.BRAINIAC_GITHUB_APP_LOGIN)
        self.assertNotIn("@", identities.BRAINIAC_GITHUB_APP_LOGIN)

    def test_garde_and_corrections_share_non_human_list(self) -> None:
        from brain_core.identities import NON_HUMAN_FORGE_LOGINS, is_non_human_forge_login

        garde_src = _GARDE.read_text(encoding="utf-8")
        corr_src = _CORRECTIONS.read_text(encoding="utf-8")
        self.assertIn("identities", garde_src)
        self.assertIn("is_non_human_forge_login", garde_src)
        self.assertIn("identities", corr_src)
        self.assertIn("is_non_human_forge_login", corr_src)
        for login in NON_HUMAN_FORGE_LOGINS:
            self.assertTrue(is_non_human_forge_login(login))

    def test_brainiac_is_not_human_for_garde_or_corrections(self) -> None:
        from brain_core.corrections import human_actor
        from brain_core.identities import BRAINIAC_GITHUB_APP_LOGIN

        view = IssueView(
            title="t",
            body="b",
            state="open",
            labels=(MISSION_GO_LABEL,),
            actors=((BRAINIAC_GITHUB_APP_LOGIN, _QUAND + timedelta(seconds=1)),),
        )
        self.assertFalse(human_event(view, launched_at=_QUAND))
        self.assertFalse(human_actor(BRAINIAC_GITHUB_APP_LOGIN))

    def test_brainiac_does_not_reset_correction_counter(self) -> None:
        from brain_core.identities import BRAINIAC_GITHUB_APP_LOGIN

        last = _QUAND
        signals = (
            CorrectionSignal("comment", BRAINIAC_GITHUB_APP_LOGIN, last + timedelta(seconds=1)),
        )
        self.assertFalse(resets(last, signals))

    def test_human_reset_behavior_unchanged(self) -> None:
        signals = (
            CorrectionSignal("comment", _AXE, _QUAND + timedelta(seconds=1)),
        )
        self.assertTrue(resets(_QUAND, signals))

    def test_default_authorized_authors_include_brainiac(self) -> None:
        from brain_core.contracts.mission import DEFAULT_AUTHORIZED_AUTHORS
        from brain_core.identities import BRAINIAC_GITHUB_APP_LOGIN

        self.assertIn(_AXE, DEFAULT_AUTHORIZED_AUTHORS)
        self.assertIn(BRAINIAC_GITHUB_APP_LOGIN, DEFAULT_AUTHORIZED_AUTHORS)
        decision = evaluate_mission(
            _issue(author=BRAINIAC_GITHUB_APP_LOGIN, mission_go_actor=_AXE, effective=AutonomyLevel.A2)
        )
        self.assertEqual(decision.status, MissionStatus.ELIGIBLE)

    def test_mission_go_a0_a1_axel_only(self) -> None:
        from brain_core.autonomy.mission import authorize_mission_go_actor
        from brain_core.identities import BRAINIAC_GITHUB_APP_LOGIN

        for level in (AutonomyLevel.A0, AutonomyLevel.A1):
            self.assertTrue(authorize_mission_go_actor(_AXE, effective=level))
            self.assertFalse(authorize_mission_go_actor(BRAINIAC_GITHUB_APP_LOGIN, effective=level))

    def test_mission_go_a2_a3_allows_brainiac(self) -> None:
        from brain_core.autonomy.mission import authorize_mission_go_actor
        from brain_core.identities import BRAINIAC_GITHUB_APP_LOGIN

        for level in (AutonomyLevel.A2, AutonomyLevel.A3):
            self.assertTrue(authorize_mission_go_actor(_AXE, effective=level))
            self.assertTrue(authorize_mission_go_actor(BRAINIAC_GITHUB_APP_LOGIN, effective=level))

    def test_evaluate_mission_refuses_brainiac_mission_go_at_a0(self) -> None:
        from brain_core.identities import BRAINIAC_GITHUB_APP_LOGIN

        decision = evaluate_mission(
            _issue(mission_go_actor=BRAINIAC_GITHUB_APP_LOGIN, effective=AutonomyLevel.A0)
        )
        self.assertEqual(decision.status, MissionStatus.REJECTED)
        self.assertIn("unauthorized_mission_go_actor", decision.reasons)

    def test_evaluate_mission_accepts_axel_mission_go_at_a0(self) -> None:
        decision = evaluate_mission(_issue(effective=AutonomyLevel.A0))
        self.assertEqual(decision.status, MissionStatus.ELIGIBLE)

    def test_evaluate_mission_launch_aligns_with_mission_go_rules(self) -> None:
        from brain_core.autonomy.mission import allowed_mission_go_actors
        from brain_core.autonomy.policy import AutonomyPolicy
        from brain_core.identities import BRAINIAC_GITHUB_APP_LOGIN

        launch = evaluate_mission_launch(AutonomyPolicy(level=AutonomyLevel.A3))
        allowed = allowed_mission_go_actors(effective=launch.effective)
        self.assertIn(_AXE, allowed)
        self.assertIn(BRAINIAC_GITHUB_APP_LOGIN, allowed)
        launch_low = evaluate_mission_launch(AutonomyPolicy(level=AutonomyLevel.A0))
        allowed_low = allowed_mission_go_actors(effective=launch_low.effective)
        self.assertIn(_AXE, allowed_low)
        self.assertNotIn(BRAINIAC_GITHUB_APP_LOGIN, allowed_low)

    def test_mission_contract_exposes_mission_go_fields(self) -> None:
        tree = ast.parse(_MISSION_CONTRACT.read_text(encoding="utf-8"))
        classes = {
            node.name
            for node in tree.body
            if isinstance(node, ast.ClassDef)
        }
        self.assertIn("IssueSnapshot", classes)
        launch_tree = ast.parse(_MISSION_LAUNCH.read_text(encoding="utf-8"))
        launch_names = {
            node.name
            for node in launch_tree.body
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
        }
        self.assertIn("authorize_mission_go_actor", launch_names)
        self.assertIn("allowed_mission_go_actors", launch_names)

    def test_orchestrateur_documents_brainiac_non_human(self) -> None:
        from brain_core.identities import BRAINIAC_GITHUB_APP_LOGIN

        text = _ORCHESTRATEUR.read_text(encoding="utf-8")
        self.assertIn(BRAINIAC_GITHUB_APP_LOGIN, text)
        section5 = text.split("## 6.")[0]
        section9 = text.split("## 9.")[1].split("## ")[0] if "## 9." in text else ""
        self.assertIn(BRAINIAC_GITHUB_APP_LOGIN, section5)
        self.assertIn(BRAINIAC_GITHUB_APP_LOGIN, section9)

    def test_no_forge_label_writes_in_sources(self) -> None:
        for rel in (
            "src/brain_core/contracts/mission.py",
            "src/brain_core/autonomy/mission.py",
            "src/brain_core/identities.py",
        ):
            source = (_REPO / rel).read_text(encoding="utf-8")
            self.assertNotIn("add_labels", source)
            self.assertNotIn("create_issue", source.lower())


class TestM1CorrectionLedgerWithBrainiac(unittest.TestCase):
    def test_brainiac_comment_after_two_attempts_stays_blocked(self) -> None:
        from brain_core.identities import BRAINIAC_GITHUB_APP_LOGIN

        ledger = MemoryCorrectionLedger(_DEPOT, alert=None)
        ledger.note(CorrectionRequest("issue", 1, "tests", "essai-1", _QUAND))
        ledger.note(
            CorrectionRequest("issue", 1, "tests", "essai-2", _QUAND + timedelta(seconds=1))
        )
        after = ledger.note(
            CorrectionRequest(
                "issue",
                1,
                "tests",
                "essai-3",
                _QUAND + timedelta(seconds=2),
                (
                    CorrectionSignal(
                        "comment",
                        BRAINIAC_GITHUB_APP_LOGIN,
                        _QUAND + timedelta(seconds=3),
                    ),
                ),
            )
        )
        self.assertEqual(after.attempts, 2)
        self.assertFalse(after.relaunch)


if __name__ == "__main__":
    unittest.main()
