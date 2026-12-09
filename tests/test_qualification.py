"""Classement d'une demande et proposition de faits, hors réseau."""

from __future__ import annotations

import ast
import unittest
from pathlib import Path

from brain_core.autonomy import AutonomyLevel, parse_policy
from brain_core.gouvernance_liste import load_governance_paths
from brain_core.qualification import prepare_facts_proposal, qualify_demand


ROOT = Path(__file__).resolve().parents[1]
FACTS_PATH = ROOT / "docs" / "faits-durables.md"
POLICY_PATH = ROOT / "docs" / "politique-autonomie.yml"
GOVERNANCE_PATH = ROOT / "docs" / "gouvernance.yml"
HOST = "example.invalid"


def _facts() -> str:
    return FACTS_PATH.read_text(encoding="utf-8")


def _policy() -> str:
    return POLICY_PATH.read_text(encoding="utf-8")


class TestQualification(unittest.TestCase):
    def test_governance_file_is_never_auto_mergeable(self) -> None:
        policy = parse_policy(_policy())
        self.assertIs(policy.auto_merge, False)
        self.assertIs(policy.level_for("policy_change"), AutonomyLevel.A0)
        for path in (
            "docs/faits-durables.md",
            "docs/politique-autonomie.yml",
            "docs/routage-runtime.yml",
            "docs/regles-anti-slop.yml",
            "docs/gouvernance.yml",
            "pyproject.toml",
            "scripts/ci/scan_secrets.py",
            ".github/workflows/ci.yml",
        ):
            decision = qualify_demand((path,), policy=policy)
            self.assertEqual(decision.kind, "gouvernance", msg=path)
            self.assertIs(decision.auto_mergeable, False)
            self.assertIs(decision.merges_automatically, False)
            self.assertIn("fichier_gouvernance", decision.reasons)
            self.assertIn("automatic_merge_forbidden", decision.reasons)

    def test_trust_paths_are_governance_and_an_unlisted_file_stays_standard(self) -> None:
        policy = _policy()
        paths = (
            "src/brain_core/contracts/mission.py",
            "src/brain_core/garde.py",
            "src/brain_core/forge/author.py",
            "src/brain_core/politique-autonomie.yml",
            "docs/promotion.md",
            "docs/politique.md",
            "docs/grille-relecteur.md",
            "docs/glossaire.md",
            "docs/plan-securite-machine.md",
            "src/brain_core/autonomy/mission.py",
        )
        for path in paths:
            self.assertTrue((ROOT / path).is_file(), msg=path)
            decision = qualify_demand((path,), policy=policy)
            self.assertEqual(decision.kind, "gouvernance", msg=path)
            self.assertIs(decision.auto_mergeable, False)
            self.assertIs(decision.merges_automatically, False)
            self.assertIn("fichier_gouvernance", decision.reasons)
        together = qualify_demand(paths, policy=policy)
        self.assertEqual(together.kind, "gouvernance")
        self.assertIn("fichier_gouvernance", together.reasons)
        self.assertIs(together.auto_mergeable, False)
        outside_path = "src/brain_core/commande.py"
        self.assertTrue((ROOT / outside_path).is_file())
        outside = qualify_demand((outside_path,), policy=policy)
        self.assertEqual(outside.kind, "standard")
        self.assertIs(outside.auto_mergeable, False)
        self.assertIs(outside.merges_automatically, False)
        self.assertNotIn("fichier_gouvernance", outside.reasons)

    def test_config_is_the_single_governance_list(self) -> None:
        listed = load_governance_paths()
        if not isinstance(listed, tuple):
            self.fail("liste de gouvernance illisible")
        self.assertIn("src/brain_core/contracts/mission.py", listed)
        self.assertIn("src/brain_core/garde.py", listed)
        self.assertIn("src/brain_core/forge/author.py", listed)
        self.assertIn("docs/gouvernance.yml", listed)
        packaged = (
            ROOT / "src" / "brain_core" / "gouvernance.yml"
        ).read_bytes()
        self.assertEqual(GOVERNANCE_PATH.read_bytes(), packaged)
        facts = _facts()
        self.assertIn("docs/gouvernance.yml", facts)
        self.assertIn("docs/glossaire.md", facts)
        active = [
            line
            for line in facts.splitlines()
            if line.startswith("- Fichiers de gouvernance") and "(obsolète" not in line
        ]
        self.assertEqual(len(active), 1)
        self.assertIn("docs/gouvernance.yml", active[0])
        self.assertNotIn("`docs/faits-durables.md`, `docs/politique-autonomie.yml`", active[0])

    def test_packaged_copy_is_read_when_repo_docs_are_absent(self) -> None:
        from brain_core import gouvernance_liste as module

        missing = Path("/nonexistent/docs/gouvernance.yml")
        self.assertFalse(missing.is_file())
        original = module._REPO_CONFIG
        module._REPO_CONFIG = missing
        try:
            listed = module.load_governance_paths()
        finally:
            module._REPO_CONFIG = original
        if not isinstance(listed, tuple) or not listed:
            self.fail("copie empaquetée illisible sans docs/")
        self.assertIn("src/brain_core/contracts/mission.py", listed)
        self.assertIn("src/brain_core/garde.py", listed)
        self.assertIn("src/brain_core/forge/author.py", listed)
        packaged = ROOT / "src" / "brain_core" / "gouvernance.yml"
        self.assertTrue(packaged.is_file())
        self.assertEqual(module._PACKAGE_CONFIG.resolve(), packaged.resolve())

    def test_standard_demand_and_unreadable_inputs(self) -> None:
        policy = _policy()
        standard = qualify_demand(
            ("src/brain_core/lecture/reader.py",),
            policy=policy,
        )
        self.assertEqual(standard.kind, "standard")
        self.assertIs(standard.auto_mergeable, False)
        self.assertIs(standard.merges_automatically, False)
        self.assertNotIn("fichier_gouvernance", standard.reasons)

        unread_policy = qualify_demand(
            ("src/brain_core/lecture/reader.py",),
            policy="auto_merge: true\n",
        )
        self.assertEqual(unread_policy.kind, "gouvernance")
        self.assertIn("politique_illisible", unread_policy.reasons)
        self.assertIs(unread_policy.auto_mergeable, False)

        empty_list = qualify_demand(
            ("src/brain_core/lecture/reader.py",),
            policy=policy,
            governance=(),
        )
        self.assertEqual(empty_list.kind, "gouvernance")
        self.assertIn("liste_vide", empty_list.reasons)

        unreadable = qualify_demand(
            (f"https://{HOST}/docs/faits-durables.md",),
            policy=policy,
        )
        self.assertEqual(unreadable.kind, "gouvernance")
        self.assertIn("chemin_illisible", unreadable.reasons)
        absolute = qualify_demand(
            ("/docs/faits-durables.md",),
            policy=policy,
        )
        self.assertEqual(absolute.kind, "gouvernance")
        self.assertIn("chemin_illisible", absolute.reasons)

    def test_proposal_adds_or_marks_without_erasing_or_writing(self) -> None:
        before = FACTS_PATH.read_bytes()
        sent: list[str] = []
        secret = "gh" + "p_" + "abcdefghijklmnopqrstuvwxyz"
        added = f"Voir https://{HOST}/note et {HOST} avec {secret}."
        proposal = prepare_facts_proposal(
            _facts(),
            policy=_policy(),
            added=added,
            commenter=sent.append,
        )
        self.assertEqual(FACTS_PATH.read_bytes(), before)
        self.assertEqual(sent, [])
        self.assertIs(proposal.file_modified, False)
        self.assertIs(proposal.comment_sent, False)
        self.assertIs(proposal.wrote_default_branch, False)
        self.assertIs(proposal.level, AutonomyLevel.A0)
        self.assertTrue(proposal.text.startswith(_facts().rstrip("\n")))
        self.assertNotIn(HOST, proposal.text[len(_facts()) :])
        self.assertNotIn("://", proposal.text[len(_facts()) :])
        self.assertNotIn(secret, proposal.text)
        self.assertIn("[adresse]", proposal.text)
        self.assertIn("[hôte]", proposal.text)
        self.assertIn("[secret]", proposal.text)

        original = "- Un fait ancien à conserver."
        document = (
            "- Fichiers de gouvernance pointent vers `docs/gouvernance.yml`.\n"
            f"{original}\n"
        )
        marked = prepare_facts_proposal(
            document,
            policy=_policy(),
            obsolete=original,
            commenter=sent.append,
        )
        self.assertIn(original, marked.text)
        self.assertIn(f"{original} (obsolète)", marked.text)
        self.assertEqual(marked.text.count("\n"), document.count("\n"))
        self.assertEqual(sent, [])
        self.assertIs(marked.wrote_default_branch, False)
        self.assertEqual(POLICY_PATH.read_text(encoding="utf-8"), _policy())

    def test_proposed_text_masks_every_host_and_ipv6_address(self) -> None:
        before = FACTS_PATH.read_bytes()
        sent: list[str] = []
        hosts = ("alpha.beta.fr", "srv.local", "box.internal", HOST)
        address = "2001:db8::1"
        original = "- Un fait déjà écrit, à conserver."
        document = f"{original}\n"
        added = "Hôtes " + " ".join(hosts) + f" et adresse {address}."
        proposal = prepare_facts_proposal(
            document,
            policy=_policy(),
            added=added,
            commenter=sent.append,
        )
        self.assertEqual(FACTS_PATH.read_bytes(), before)
        self.assertEqual(POLICY_PATH.read_text(encoding="utf-8"), _policy())
        self.assertEqual(sent, [])
        self.assertIs(proposal.file_modified, False)
        self.assertIs(proposal.comment_sent, False)
        self.assertIs(proposal.wrote_default_branch, False)
        self.assertTrue(proposal.text.startswith(document))
        self.assertEqual(proposal.text.count(original), 1)
        addition = proposal.text[len(document) :]
        for host in hosts:
            self.assertNotIn(host, addition)
        self.assertNotIn(address, addition)
        self.assertNotIn("://", addition)
        self.assertIn("[hôte]", addition)
        self.assertIn("[adresse]", addition)

    def test_sources_do_not_start_a_harness_or_import_a_private_client(self) -> None:
        path = ROOT / "src" / "brain_core" / "qualification.py"
        content = path.read_text(encoding="utf-8")
        tree = ast.parse(content)
        modules: list[str] = []
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                modules.extend(alias.name for alias in node.names)
            elif isinstance(node, ast.ImportFrom):
                modules.append(node.module or "")
        joined = " ".join(modules)
        self.assertNotIn("gitea", joined)
        self.assertNotIn("harnais", joined)
        self.assertNotIn("urllib", joined)
        self.assertNotIn("socket", content)
        self.assertNotIn("webhook", content.lower())
        self.assertNotIn("add_comment", content)
        for line in (
            "issue: A0",
            "code: A1",
            "approve: A0",
            "merge: A2",
            "deploy: A0",
            "policy_change: A0",
            "scope_change: A0",
            "mission_launch: A0",
            "auto_merge: false",
        ):
            self.assertIn(line, _policy())


if __name__ == "__main__":
    unittest.main()
