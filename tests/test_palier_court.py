"""Palier injecté : A0 inchangé, A2 déploiement, A3 hors zone."""

from __future__ import annotations

import unittest
from pathlib import Path

from brain_core.autonomy import (
    STAGING_VALIDATED_KIND,
    ActorRole,
    AutonomyLevel,
    MergeActor,
    ReferencedProof,
    evaluate_merge_guard,
    evaluate_mission_launch,
    evaluate_production,
    parse_policy,
)


ROOT = Path(__file__).resolve().parents[1]
OUTSIDE = "src/brain_core/lecture/reader.py"
_OWNER = MergeActor(role=ActorRole.OWNER, name="proprietaire")
_ZONES = (
    ("src/brain_core/paiement/__init__.py", "argent"),
    ("src/brain_core/donnees_perso/__init__.py", "donnees_perso"),
    ("src/brain_core/forge/app_token.py", "secu_auth"),
    ("src/brain_core/persistence/migrations.py", "migrations"),
    ("src/brain_core/recette.py", "publication_externe"),
    ("docs/glossaire.md", "gouvernance"),
    ("src/brain_core/fusion_ci.py", "meta_gouvernance"),
)


def _proof() -> ReferencedProof:
    return ReferencedProof(
        reference="preuve-staging",
        kind=STAGING_VALIDATED_KIND,
        summary="Staging contrôlé.",
    )


class TestPalierCourt(unittest.TestCase):
    def test_depot_reste_sans_promotion_ni_fusion_ni_deploiement(self) -> None:
        policy = parse_policy(
            (ROOT / "docs" / "politique-autonomie.yml").read_text(encoding="utf-8")
        )
        self.assertIs(policy.level_for("deploy"), AutonomyLevel.A0)
        self.assertIs(policy.level_for("mission_launch"), AutonomyLevel.A0)
        self.assertIs(policy.level_for("merge"), AutonomyLevel.A2)
        launch = evaluate_mission_launch(policy, paths=(OUTSIDE,))
        self.assertIs(launch.level, AutonomyLevel.A0)
        self.assertIs(launch.promoted, False)
        guard = evaluate_merge_guard(
            _OWNER,
            owner_written_yes=True,
            policy=policy,
            paths=(OUTSIDE,),
        )
        self.assertFalse(guard.merge_permitted)
        self.assertIs(guard.merges_automatically, False)
        self.assertIs(guard.agent_may_merge, False)
        produced = evaluate_production(
            (_proof(),),
            owner_written_yes=True,
            policy=policy,
            paths=(OUTSIDE,),
        )
        self.assertFalse(produced.deploy_permitted)
        self.assertIs(produced.deploys, False)

    def test_a1_ne_promeut_pas_et_refuse_fusion_et_deploiement(self) -> None:
        policy = parse_policy("code: A1\n")
        launch = evaluate_mission_launch(policy, paths=(OUTSIDE,))
        self.assertIs(launch.level, AutonomyLevel.A0)
        self.assertIs(launch.promoted, False)
        guard = evaluate_merge_guard(
            _OWNER, owner_written_yes=True, policy=policy, paths=(OUTSIDE,)
        )
        self.assertFalse(guard.merge_permitted)
        produced = evaluate_production(
            (_proof(),),
            owner_written_yes=True,
            policy=policy,
            paths=(OUTSIDE,),
        )
        self.assertFalse(produced.deploy_permitted)
        self.assertIs(produced.deploys, False)

    def test_a2_deploiement_hors_zone_permis_et_fusion_refusee(self) -> None:
        policy = parse_policy("deploy: A2\nmerge: A2\n")
        produced = evaluate_production(
            (_proof(),),
            owner_written_yes=True,
            policy=policy,
            paths=(OUTSIDE,),
        )
        self.assertTrue(produced.deploy_permitted)
        self.assertTrue(produced.allowed)
        self.assertEqual(produced.reasons, ())
        self.assertIs(produced.deploys, False)
        guard = evaluate_merge_guard(
            _OWNER, owner_written_yes=True, policy=policy, paths=(OUTSIDE,)
        )
        self.assertFalse(guard.merge_permitted)
        self.assertIs(guard.merges_automatically, False)
        blocked = evaluate_production(
            (_proof(),),
            owner_written_yes=True,
            policy=policy,
            paths=("src/brain_core/paiement/__init__.py",),
        )
        self.assertFalse(blocked.deploy_permitted)
        self.assertIs(blocked.deploys, False)
        self.assertIn("argent", blocked.reasons)

    def test_a3_lancement_et_fusion_hors_zone_permis(self) -> None:
        policy = parse_policy("mission_launch: A3\nmerge: A3\ndeploy: A3\n")
        launch = evaluate_mission_launch(policy, paths=(OUTSIDE,))
        self.assertIs(launch.level, AutonomyLevel.A3)
        self.assertIs(launch.promoted, True)
        self.assertEqual(launch.reasons, ())
        guard = evaluate_merge_guard(
            _OWNER, owner_written_yes=True, policy=policy, paths=(OUTSIDE,)
        )
        self.assertTrue(guard.merge_permitted)
        self.assertIs(guard.merges_automatically, False)
        self.assertIs(guard.agent_may_merge, False)
        self.assertIs(guard.allowed, True)
        produced = evaluate_production(
            (_proof(),),
            owner_written_yes=True,
            policy=policy,
            paths=(OUTSIDE,),
        )
        self.assertTrue(produced.deploy_permitted)
        self.assertIs(produced.deploys, False)

    def test_a3_zone_ou_gouvernance_refusent_en_nommant_la_zone(self) -> None:
        policy = parse_policy("mission_launch: A3\nmerge: A3\ndeploy: A3\n")
        for path, reason in _ZONES:
            with self.subTest(path=path, reason=reason):
                launch = evaluate_mission_launch(policy, paths=(path,))
                self.assertIs(launch.level, AutonomyLevel.A0)
                self.assertIs(launch.promoted, False)
                self.assertIn(reason, launch.reasons)
                guard = evaluate_merge_guard(
                    _OWNER, owner_written_yes=True, policy=policy, paths=(path,)
                )
                self.assertFalse(guard.merge_permitted)
                self.assertIs(guard.merges_automatically, False)
                self.assertIn(reason, guard.reasons)
                produced = evaluate_production(
                    (_proof(),),
                    owner_written_yes=True,
                    policy=policy,
                    paths=(path,),
                )
                self.assertFalse(produced.deploy_permitted)
                self.assertFalse(produced.allowed)
                self.assertIs(produced.deploys, False)
                self.assertIn(reason, produced.reasons)


if __name__ == "__main__":
    unittest.main()
