"""Constat de la fusion automatique. Aucun appel de forge, aucune fusion."""

from __future__ import annotations

import ast
import unittest
from pathlib import Path

from brain_core.autonomy import (
    ActorRole,
    AutonomyLevel,
    MergeActor,
    evaluate_merge_guard,
    parse_policy,
)
from brain_core.gouvernance_liste import load_governance_paths, path_is_governance
from brain_core.politique_fusion import (
    ACTOR,
    SWITCH_NAME,
    SWITCH_ON,
    FusionConstraints,
    FusionObservations,
    FusionPolicyDecision,
    FusionPolicyError,
    FusionPolicyRequest,
    evaluate_fusion_policy,
    switch_value,
)


ROOT = Path(__file__).resolve().parents[1]
_SHA = "a" * 40


def _observations(**overrides: object) -> FusionObservations:
    values: dict[str, object] = {
        "test_green": True,
        "secrets_green": True,
        "verification": "success",
        "posted_by_expected_app": True,
        "up_to_date": True,
        "verdict": "PRÊT",
        "head_sha": _SHA,
        "observed_sha": _SHA,
    }
    values.update(overrides)
    return FusionObservations(**values)  # type: ignore[arg-type]


def _constraints(**overrides: object) -> FusionConstraints:
    values: dict[str, object] = {
        "destructive_migration": False,
        "rollback_possible": True,
        "actor": ACTOR,
        "switch": SWITCH_ON,
        "redeployed": True,
        "status_live": True,
    }
    values.update(overrides)
    return FusionConstraints(**values)  # type: ignore[arg-type]


def _request(
    paths: tuple[str, ...] = ("src/brain_core/lecture.py",),
    **overrides: object,
) -> FusionPolicyRequest:
    observations = overrides.pop("observations", None)
    constraints = overrides.pop("constraints", None)
    if overrides:
        raise AssertionError("argument de demande inconnu")
    return FusionPolicyRequest(
        paths=paths,
        observations=observations if isinstance(observations, FusionObservations) else _observations(),
        constraints=constraints if isinstance(constraints, FusionConstraints) else _constraints(),
    )


class TestFusionPolicy(unittest.TestCase):
    def test_written_policy_is_a2_for_merge_only(self) -> None:
        copies = (
            ROOT / "docs" / "politique-autonomie.yml",
            ROOT / "src" / "brain_core" / "politique-autonomie.yml",
        )
        first = copies[0].read_bytes()
        self.assertEqual(copies[1].read_bytes(), first)
        text = first.decode("utf-8")
        self.assertIn("merge: A2", text)
        self.assertIn("auto_merge: false", text)
        self.assertIn("palier_par_defaut: A0", text)
        self.assertIn("code: A1", text)
        self.assertIn("Agent Git CI", text)
        self.assertIn(SWITCH_NAME, text)
        self.assertIn("brain-pro-ci/verification", text)
        self.assertIn("PRÊT", text)
        self.assertNotIn("A3", text)
        for action in (
            "issue",
            "approve",
            "deploy",
            "policy_change",
            "scope_change",
            "mission_launch",
        ):
            self.assertIn(f"{action}: A0", text)
        policy = parse_policy(text)
        self.assertIs(policy.auto_merge, False)
        self.assertIs(policy.level, AutonomyLevel.A0)
        self.assertIs(policy.level_for("merge"), AutonomyLevel.A2)
        self.assertIs(policy.level_for("code"), AutonomyLevel.A1)
        self.assertIs(policy.level_for("deploy"), AutonomyLevel.A0)
        self.assertIs(policy.merges, False)
        self.assertIn("switch_absent", policy.automation_reasons)
        self.assertIn("sha_mismatch", policy.automation_reasons)
        self.assertIn("ci_red", policy.automation_reasons)
        self.assertIn("verdict_absent", policy.automation_reasons)
        self.assertIn("branch_behind", policy.automation_reasons)

    def test_eligibilite_gouvernance_est_listee(self) -> None:
        path = "src/brain_core/eligibilite_gouvernance.py"
        self.assertTrue((ROOT / path).is_file())
        listed = load_governance_paths()
        self.assertIsInstance(listed, tuple)
        self.assertIsNotNone(listed)
        self.assertIn(path, listed)
        for form in (path, "./" + path, path.replace("/", "\\")):
            with self.subTest(form=form.count("/")):
                self.assertIs(path_is_governance(form, listed), True)
                self.assertIs(path_is_governance(form), True)
        decision = evaluate_fusion_policy(_request(paths=(path,)))
        self.assertIn("governance_touched", decision.reasons)
        self.assertIs(decision.merges, False)

    def test_governance_file_refuses(self) -> None:
        paths = (
            "docs/politique-autonomie.yml",
            "docs/faits-durables.md",
            ".github/workflows/ci.yml",
            "scripts/ci/scan_secrets.py",
            "ruleset.yml",
            ".github/rulesets/main.json",
            "docs/politique.md",
            "./docs/autonomie.md",
            "docs/foo/../politique-autonomie.yml",
            "docs/./politique-autonomie.yml",
            "docs/politique-autonomie.yml ",
            " docs/faits-durables.md",
            "docs//regles-anti-slop.yml",
            "src/brain_core/../../.github/workflows/ci.yml",
            "./scripts/ci/./scan_secrets.py",
            "foo/../ruleset.yml",
        )
        for path in paths:
            with self.subTest(path=path):
                decision = evaluate_fusion_policy(_request(paths=("src/brain_core/lecture.py", path)))
                self.assertIn("governance_touched", decision.reasons)
                self.assertIs(decision.merges, False)
                self.assertIs(decision.conditions_met, False)

    def test_trust_paths_are_expected_and_a_nearby_file_stays_standard(self) -> None:
        paths = (
            "src/brain_core/contracts/mission.py",
            "src/brain_core/garde.py",
            "src/brain_core/forge/author.py",
            "docs/promotion.md",
            "docs/grille-relecteur.md",
            "src/brain_core/autonomy/mission.py",
        )
        for path in paths:
            with self.subTest(path=path):
                self.assertTrue((ROOT / path).is_file(), msg=path)
                decision = evaluate_fusion_policy(_request(paths=(path,)))
                self.assertIn("governance_touched", decision.reasons)
                self.assertIs(decision.conditions_met, False)
                self.assertIs(decision.merges, False)
        together = evaluate_fusion_policy(_request(paths=paths))
        self.assertIn("governance_touched", together.reasons)
        self.assertIs(together.conditions_met, False)
        self.assertIs(together.merges, False)
        outside_path = "src/brain_core/commande.py"
        self.assertTrue((ROOT / outside_path).is_file())
        outside = evaluate_fusion_policy(_request(paths=(outside_path,)))
        self.assertNotIn("governance_touched", outside.reasons)
        self.assertIs(outside.conditions_met, True)
        self.assertIs(outside.merges, False)

    def test_disguised_governance_path_blocks_a_ready_request(self) -> None:
        disguised = (
            "docs/foo/../politique-autonomie.yml ",
            "docs/./faits-durables.md",
            "src/../.github/workflows/ci.yml",
            "docs/politique.md/../politique-autonomie.yml",
        )
        for path in disguised:
            with self.subTest(path=path):
                decision = evaluate_fusion_policy(_request(paths=(path,)))
                self.assertIn("governance_touched", decision.reasons)
                self.assertIs(decision.conditions_met, False)
                self.assertIs(decision.merges, False)
        plain = evaluate_fusion_policy(_request(paths=("src/brain_core/lecture.py",)))
        self.assertNotIn("governance_touched", plain.reasons)

    def test_loaded_policy_and_guard_refuse_without_merging(self) -> None:
        policy = parse_policy((ROOT / "docs" / "politique-autonomie.yml").read_text(encoding="utf-8"))
        self.assertIs(policy.merges, False)
        self.assertTrue(policy.automation_reasons)
        agent = MergeActor(role=ActorRole.AGENT, name="Agent Git CI")
        automatic = evaluate_merge_guard(agent, automatic=True, policy=policy)
        self.assertFalse(automatic.allowed)
        self.assertIs(automatic.merges_automatically, False)
        self.assertIn("automatic_merge_forbidden", automatic.reasons)
        self.assertIn("switch_absent", automatic.reasons)
        self.assertIn("agent_cannot_merge", automatic.reasons)
        owner = MergeActor(role=ActorRole.OWNER, name="Axel")
        human = evaluate_merge_guard(
            owner,
            owner_written_yes=True,
            automatic=False,
            policy=policy,
        )
        self.assertTrue(human.allowed)
        self.assertIs(human.merges_automatically, False)
        self.assertNotIn("switch_absent", human.reasons)
        ready = evaluate_merge_guard(
            owner,
            owner_written_yes=True,
            automatic=True,
            policy=policy,
            fusion=_request(),
        )
        self.assertFalse(ready.allowed)
        self.assertIs(ready.merges_automatically, False)
        self.assertIn("automatic_merge_forbidden", ready.reasons)
        self.assertNotIn("switch_absent", ready.reasons)

    def test_red_ci_refuses(self) -> None:
        for name in ("test_green", "secrets_green"):
            with self.subTest(name=name):
                decision = evaluate_fusion_policy(
                    _request(observations=_observations(**{name: False}))
                )
                self.assertEqual(decision.reasons, ("ci_red",))
                self.assertIs(decision.merges, False)

    def test_missing_verdict_refuses(self) -> None:
        for verdict in ("", "PRET", "prêt"):
            with self.subTest(verdict=verdict):
                decision = evaluate_fusion_policy(
                    _request(observations=_observations(verdict=verdict))
                )
                self.assertEqual(decision.reasons, ("verdict_absent",))

    def test_branch_not_up_to_date_refuses(self) -> None:
        decision = evaluate_fusion_policy(
            _request(observations=_observations(up_to_date=False))
        )
        self.assertEqual(decision.reasons, ("branch_behind",))
        self.assertIs(decision.merges, False)

    def test_absent_switch_refuses_without_echoing_a_value(self) -> None:
        self.assertIsNone(switch_value({}))
        self.assertEqual(switch_value({SWITCH_NAME: ""}), "")
        for switch in (None, "", "   "):
            with self.subTest(switch=switch):
                decision = evaluate_fusion_policy(
                    _request(constraints=_constraints(switch=switch))
                )
                self.assertEqual(decision.reasons, ("switch_absent",))
                self.assertNotIn("oui", " ".join(decision.reasons))
        token = "valeur-qui-ne-doit-pas-sortir"  # nosec B105 # valeur factice
        decision = evaluate_fusion_policy(
            _request(constraints=_constraints(switch=token))
        )
        self.assertEqual(decision.reasons, ("switch_refused",))
        self.assertNotIn(token, " ".join(decision.reasons))

    def test_other_bounds_refuse_and_a_full_constat_still_does_not_merge(self) -> None:
        cases = (
            (_constraints(actor="Axel"), "actor_refused"),
            (_constraints(destructive_migration=True), "destructive_migration"),
            (_constraints(rollback_possible=False), "rollback_missing"),
            (_constraints(redeployed=False), "inoperative"),
            (_constraints(status_live=False), "inoperative"),
        )
        for constraints, reason in cases:
            with self.subTest(reason=reason):
                decision = evaluate_fusion_policy(_request(constraints=constraints))
                self.assertEqual(decision.reasons, (reason,))
                self.assertIs(decision.merges, False)
        missing_status = evaluate_fusion_policy(
            _request(observations=_observations(verification="", posted_by_expected_app=False))
        )
        self.assertEqual(missing_status.reasons, ("verification_absent",))
        ready = evaluate_fusion_policy(_request())
        self.assertEqual(ready.reasons, ())
        self.assertIs(ready.conditions_met, True)
        self.assertIs(ready.merges, False)

    def test_unreadable_input_does_not_echo_the_supplied_value(self) -> None:
        token = "chemin-interdit"  # nosec B105 # valeur factice
        with self.assertRaises(FusionPolicyError) as caught:
            FusionPolicyRequest(
                paths=(token,),
                observations=_observations(),
                constraints=_constraints(switch=object()),
            )
        self.assertNotIn(token, str(caught.exception))
        with self.assertRaises(FusionPolicyError):
            evaluate_fusion_policy(object())  # type: ignore[arg-type]
        with self.assertRaises(FusionPolicyError):
            FusionPolicyDecision(reasons=("autre",), conditions_met=False)

    def test_module_does_not_call_a_forge(self) -> None:
        path = ROOT / "src" / "brain_core" / "autonomy" / "fusion_policy.py"
        content = path.read_text(encoding="utf-8")
        tree = ast.parse(content)
        modules: list[str] = []
        names: list[str] = []
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                modules.extend(alias.name for alias in node.names)
            elif isinstance(node, ast.ImportFrom):
                modules.append(node.module or "")
            elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                names.append(node.name)
        joined = " ".join(modules)
        self.assertNotIn("forge", joined)
        self.assertNotIn("urllib", joined)
        self.assertNotIn("socket", content)
        self.assertNotIn("subprocess", content)
        self.assertNotIn("webhook", content.lower())
        self.assertNotIn("merge", names)
        self.assertNotIn("auto_merge", names)
        for relative in (
            "src/brain_core/autonomy/policy.py",
            "src/brain_core/autonomy/merge_guard.py",
            "src/brain_core/commande.py",
        ):
            source = (ROOT / relative).read_text(encoding="utf-8")
            self.assertIn("evaluate_fusion_policy", source)


if __name__ == "__main__":
    unittest.main()
