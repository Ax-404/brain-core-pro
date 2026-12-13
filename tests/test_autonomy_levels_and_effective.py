"""Tests hors réseau des paliers, de la politique et du palier effectif."""

from __future__ import annotations

import ast
import re
import unittest
from pathlib import Path

import brain_core
from brain_core.autonomy import (
    STAGING_VALIDATED_KIND,
    AutonomyLevel,
    AutonomyPolicy,
    Interrupteur,
    EffectiveLevel,
    Incident,
    InvalidAutonomyError,
    effective_level,
    parse_policy,
)


ROOT = Path(__file__).resolve().parents[1]
AUTONOMY_DIR = ROOT / "src" / "brain_core" / "autonomy"
POLICY_PATH = ROOT / "docs" / "politique-autonomie.yml"
FAITS_PATH = ROOT / "docs" / "faits-durables.md"
AUTONOMY_DOC = ROOT / "docs" / "autonomie.md"


def _forbidden_name_pattern() -> re.Pattern[str]:
    names = (
        "git" + "hub",
        "git" + "ea",
        "git" + "lab",
        "bit" + "bucket",
    )
    return re.compile(r"\b(?:" + "|".join(names) + r")\b", re.IGNORECASE)


class TestLevelsAndPolicy(unittest.TestCase):
    def test_default_policy_and_effective_level_start_at_a0(self) -> None:
        policy = AutonomyPolicy()
        self.assertIs(policy.level, AutonomyLevel.A0)
        self.assertIs(policy.auto_merge, False)

        snapshot = effective_level()
        self.assertIs(snapshot.policy, AutonomyLevel.A0)
        self.assertIs(snapshot.incident, AutonomyLevel.A3)
        self.assertIs(snapshot.interrupteur, AutonomyLevel.A3)
        self.assertIs(snapshot.effective, AutonomyLevel.A0)

    def test_repository_policy_is_a0_without_automatic_merge(self) -> None:
        policy = parse_policy(POLICY_PATH.read_text(encoding="utf-8"))
        self.assertIs(policy.level, AutonomyLevel.A0)
        self.assertIs(policy.auto_merge, False)

    def test_missing_keys_default_to_a0_and_comments_are_ignored(self) -> None:
        self.assertEqual(parse_policy(""), AutonomyPolicy())
        self.assertEqual(parse_policy("\n# palier_par_defaut: A3\n"), AutonomyPolicy())
        declared = parse_policy(
            "# plafond ecrit\npalier_par_defaut: A2\nauto_merge: false\n"
        )
        self.assertIs(declared.level, AutonomyLevel.A2)
        self.assertIs(declared.auto_merge, False)

    def test_automatic_merge_and_unknown_policy_values_are_rejected(self) -> None:
        with self.assertRaises(InvalidAutonomyError):
            AutonomyPolicy(auto_merge=True)
        with self.assertRaises(InvalidAutonomyError):
            AutonomyPolicy(level="A0")  # type: ignore[arg-type]
        with self.assertRaises(InvalidAutonomyError):
            AutonomyPolicy(auto_merge=0)  # type: ignore[arg-type]
        for text in (
            "auto_merge: true\n",
            "auto_merge: True\n",
            "palier_par_defaut: A4\n",
            "palier_par_defaut: A0\npalier_par_defaut: A1\n",
            "autre_cle: A0\n",
            "palier sans separateur\n",
            "palier_par_defaut: a0\n",
        ):
            with self.subTest(text=text):
                with self.assertRaises(InvalidAutonomyError):
                    parse_policy(text)
        with self.assertRaises(InvalidAutonomyError):
            parse_policy(None)  # type: ignore[arg-type]

    def test_action_levels_accept_only_the_written_values(self) -> None:
        policy = parse_policy(POLICY_PATH.read_text(encoding="utf-8"))
        for action in (
            "issue",
            "code",
            "approve",
            "merge",
            "deploy",
            "policy_change",
            "scope_change",
            "mission_launch",
        ):
            if action == "code":
                expected = AutonomyLevel.A1
            elif action == "merge":
                expected = AutonomyLevel.A2
            else:
                expected = AutonomyLevel.A0
            self.assertIs(policy.level_for(action), expected)
        raised = parse_policy(
            "issue: A2\ncode: A2\napprove: A2\nmerge: A2\n"
        )
        self.assertIs(raised.level_for("code"), AutonomyLevel.A2)
        self.assertIs(raised.level_for("mission_launch"), AutonomyLevel.A0)
        self.assertIs(raised.level, AutonomyLevel.A0)
        self.assertIs(parse_policy("deploy: A2\n").level_for("deploy"), AutonomyLevel.A2)
        self.assertIs(parse_policy("deploy: A3\n").level_for("deploy"), AutonomyLevel.A3)
        self.assertIs(parse_policy("merge: A3\n").level_for("merge"), AutonomyLevel.A3)
        self.assertIs(
            parse_policy("mission_launch: A3\n").level_for("mission_launch"),
            AutonomyLevel.A3,
        )
        for text in (
            "mission_launch: A2\n",
            "mission_launch: A1\n",
            "deploy: A1\n",
            "policy_change: A3\n",
            "scope_change: A2\n",
            "code: A3\n",
        ):
            with self.subTest(text=text):
                with self.assertRaises(InvalidAutonomyError):
                    parse_policy(text)

    def test_parser_reads_a1_for_code_and_refuses_it_for_mission_launch(self) -> None:
        for action in ("issue", "code", "approve", "merge"):
            with self.subTest(action=action):
                read = parse_policy(f"{action}: A1\n")
                self.assertIs(read.level_for(action), AutonomyLevel.A1)
        written = parse_policy(POLICY_PATH.read_text(encoding="utf-8"))
        self.assertIs(written.level_for("code"), AutonomyLevel.A1)
        self.assertIs(written.level, AutonomyLevel.A0)
        self.assertIs(written.auto_merge, False)
        for action in ("deploy", "policy_change", "scope_change", "mission_launch"):
            with self.subTest(action=action):
                self.assertIs(written.level_for(action), AutonomyLevel.A0)
                with self.assertRaises(InvalidAutonomyError):
                    parse_policy(f"{action}: A1\n")

    def test_effective_level_is_the_lowest_of_policy_incident_and_circuit(self) -> None:
        cases = (
            (AutonomyLevel.A2, (), False, AutonomyLevel.A2),
            (AutonomyLevel.A0, (AutonomyLevel.A1,), False, AutonomyLevel.A0),
            (AutonomyLevel.A3, (AutonomyLevel.A2, AutonomyLevel.A1), False, AutonomyLevel.A1),
            (AutonomyLevel.A3, (AutonomyLevel.A2,), True, AutonomyLevel.A0),
            (AutonomyLevel.A2, (), True, AutonomyLevel.A0),
        )
        for policy_level, ceilings, engaged, expected in cases:
            with self.subTest(policy=policy_level, ceilings=ceilings, engaged=engaged):
                incidents = tuple(
                    Incident(
                        reference=f"incident-{index}",
                        ceiling=ceiling,
                        summary="Baisse constatée.",
                    )
                    for index, ceiling in enumerate(ceilings, start=1)
                )
                interrupteur = Interrupteur(
                    engaged=engaged,
                    reference="interrupteur-1" if engaged else None,
                )
                snapshot = effective_level(
                    AutonomyPolicy(level=policy_level),
                    incidents=incidents,
                    interrupteur=interrupteur,
                )
                self.assertIs(snapshot.effective, expected)
                self.assertIs(
                    snapshot.effective,
                    min(
                        (snapshot.policy, snapshot.incident, snapshot.interrupteur),
                        key=lambda level: list(AutonomyLevel).index(level),
                    ),
                )

    def test_active_incident_lowers_immediately_and_inactive_does_not(self) -> None:
        policy = AutonomyPolicy(level=AutonomyLevel.A2)
        incident = Incident(
            reference="incident-7",
            ceiling=AutonomyLevel.A0,
            summary="Régression constatée.",
        )
        lowered = effective_level(policy, incidents=(incident,))
        self.assertIs(lowered.policy, AutonomyLevel.A2)
        self.assertIs(lowered.incident, AutonomyLevel.A0)
        self.assertIs(lowered.effective, AutonomyLevel.A0)

        paused = Incident(
            reference="incident-7",
            ceiling=AutonomyLevel.A0,
            summary="Régression constatée.",
            active=False,
        )
        restored = effective_level(policy, incidents=(paused,))
        self.assertIs(restored.incident, AutonomyLevel.A3)
        self.assertIs(restored.effective, AutonomyLevel.A2)
        self.assertIs(policy.level, AutonomyLevel.A2)

    def test_incident_and_circuit_reject_invalid_constraints(self) -> None:
        with self.assertRaises(InvalidAutonomyError):
            Incident(
                reference="incident-haut",
                ceiling=AutonomyLevel.A3,
                summary="Ne doit pas passer.",
            )
        with self.assertRaises(InvalidAutonomyError):
            Incident(reference="   ", ceiling=AutonomyLevel.A0, summary="Vide.")
        with self.assertRaises(InvalidAutonomyError):
            Incident(
                reference="nota://incident",
                ceiling=AutonomyLevel.A1,
                summary="Adresse refusée.",
            )
        with self.assertRaises(InvalidAutonomyError):
            Interrupteur(engaged=True)
        with self.assertRaises(InvalidAutonomyError):
            Interrupteur(engaged=True, reference="   ")
        with self.assertRaises(InvalidAutonomyError):
            effective_level(incidents=("incident",))  # type: ignore[arg-type]
        with self.assertRaises(InvalidAutonomyError):
            EffectiveLevel(
                policy=AutonomyLevel.A0,
                incident=AutonomyLevel.A0,
                interrupteur=AutonomyLevel.A0,
                effective=AutonomyLevel.A1,
            )


class TestAutonomyPackageBoundaries(unittest.TestCase):
    def test_public_exports_keep_the_merged_packages(self) -> None:
        self.assertEqual(
            list(brain_core.__all__),
            ["autonomy", "contracts", "forge", "harnais", "lecture", "orchestrateur", "persistence"],
        )
        import brain_core.autonomy as autonomy

        for name in autonomy.__all__:
            self.assertTrue(hasattr(autonomy, name), msg=name)
        self.assertEqual(STAGING_VALIDATED_KIND, "staging validé")

    def test_domain_sources_cite_no_forge_client_or_inbound_hook(self) -> None:
        forbidden_names = _forbidden_name_pattern()
        forbidden_tokens = ("web" + "hook",)
        allowed_modules = {
            "__future__",
            "dataclasses",
            "datetime",
            "enum",
            "typing",
        }
        forbidden_functions = {
            "merge",
            "auto_merge",
            "promote",
            "apply_rise",
            "deploy",
            "webhook",
        }
        python_files = sorted(AUTONOMY_DIR.glob("*.py"))
        self.assertGreaterEqual(len(python_files), 10)
        documents = (AUTONOMY_DOC, FAITS_PATH)
        for path in (*python_files, *documents):
            content = path.read_text(encoding="utf-8")
            if path == FAITS_PATH:
                content = next(
                    line
                    for line in content.splitlines()
                    if line.startswith("- Autonomie (")
                )
            match = forbidden_names.search(content)
            self.assertIsNone(match, msg=f"{path.name}: {match}")
            if path.suffix == ".py":
                for token in forbidden_tokens:
                    self.assertNotIn(token, content.lower())
                tree = ast.parse(content)
                for node in ast.walk(tree):
                    if isinstance(node, ast.Import):
                        modules = [alias.name for alias in node.names]
                    elif isinstance(node, ast.ImportFrom):
                        modules = [node.module or ""]
                    else:
                        modules = []
                    for module in modules:
                        root_name = module.split(".", 1)[0]
                        if module.startswith("brain_core."):
                            self.assertTrue(
                                module.startswith("brain_core.autonomy")
                                or module == "brain_core.gouvernance_liste",
                                msg=module,
                            )
                        else:
                            self.assertIn(root_name, allowed_modules, msg=module)
                    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                        self.assertNotIn(node.name, forbidden_functions)

    def test_durable_facts_keep_both_merged_entries_and_add_autonomy(self) -> None:
        text = FAITS_PATH.read_text(encoding="utf-8")
        self.assertIn(
            "adaptateur d'exécution neutre avec implémentation nulle",
            text,
        )
        self.assertIn("BRAIN_CORE_DATABASE_URL", text)
        self.assertIn("migrations SQL réversibles numérotées à partir de `0001`", text)
        self.assertIn("`brain_core.contracts`", text)
        self.assertIn("`brain_core.persistence`", text)
        self.assertIn("`brain_core.autonomy`", text)
        self.assertIn("15 missions", text)
        self.assertIn("3600", text)
        self.assertIn("2 retours", text)
        self.assertIn("une mission comptée est une demande de fusion", text)
        self.assertNotIn("10 fusions", text)
        self.assertNotIn("3 jours", text)
        self.assertIn("preuve « staging validé »", text)
        self.assertIn("aucun webhook", text)
        self.assertNotIn("<<<<<<<", text)
        self.assertIn("- Brief :", text)
        self.assertIn("`### OBJECTIF`", text)
        self.assertIn("- Sécurité : le verdict traite chaque point", text)


if __name__ == "__main__":
    unittest.main()
