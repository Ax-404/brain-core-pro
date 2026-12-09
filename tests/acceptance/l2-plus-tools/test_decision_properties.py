"""Propriétés des fonctions de décision : promotion, fusion, qualification."""

from __future__ import annotations

import unittest

from hypothesis import HealthCheck, given, settings, strategies as st

from brain_core.autonomy import AutonomyPolicy
from brain_core.environnement import CODES, PROD, STAGING, decide
from brain_core.politique_fusion import (
    ACTOR,
    SWITCH_ON,
    FusionConstraints,
    FusionObservations,
    FusionPolicyRequest,
    evaluate_fusion_policy,
)
from brain_core.qualification import qualify_demand


_ENV = st.sampled_from([STAGING, PROD, "", "autre"])
_CODE = st.sampled_from(sorted(CODES))
_PATH = st.sampled_from(
    (
        "src/brain_core/lecture/reader.py",
        "docs/faits-durables.md",
        "docs/gouvernance.yml",
        "pyproject.toml",
        "src/brain_core/autonomy/mission.py",
    )
)


class TestDecisionProperties(unittest.TestCase):
    @settings(
        max_examples=80,
        deadline=None,
        suppress_health_check=[HealthCheck.differing_executors],
    )
    @given(
        current=st.sampled_from([STAGING, PROD]),
        requested=_ENV,
        codes=st.frozensets(_CODE),
    )
    def test_promotion_never_deploys(
        self, current: str, requested: str, codes: frozenset[str]
    ) -> None:
        decision = decide(current, requested, codes)
        self.assertIs(decision.deploys, False)
        if requested not in {STAGING, PROD}:
            self.assertEqual(decision.decision, "refused")
            self.assertEqual(decision.reason, "unknown")
            self.assertIs(decision.persist, False)
        elif current == requested:
            self.assertEqual(decision.decision, "unchanged")
            self.assertIs(decision.persist, False)
        elif current == STAGING and requested == PROD:
            if CODES <= codes:
                self.assertEqual(decision.decision, "accepted")
                self.assertEqual(decision.reason, "promotion")
                self.assertEqual(decision.environment, PROD)
                self.assertIs(decision.persist, True)
            else:
                self.assertEqual(decision.decision, "refused")
                self.assertEqual(decision.reason, "promotion_incomplete")
                self.assertIs(decision.persist, False)
        elif current == PROD and requested == STAGING:
            self.assertEqual(decision.decision, "accepted")
            self.assertEqual(decision.reason, "rollback")
            self.assertIs(decision.persist, True)

    @settings(
        max_examples=60,
        deadline=None,
        suppress_health_check=[HealthCheck.differing_executors],
    )
    @given(
        paths=st.lists(_PATH, max_size=4),
        test_green=st.booleans(),
        secrets_green=st.booleans(),
        verification=st.sampled_from(["success", "failure", ""]),
        posted=st.booleans(),
        up_to_date=st.booleans(),
        verdict=st.sampled_from(["PRÊT", "NON", ""]),
        destructive=st.booleans(),
        rollback=st.booleans(),
        actor=st.sampled_from([ACTOR, "autre", ""]),
        switch=st.one_of(st.none(), st.sampled_from([SWITCH_ON, "non", ""])),
        redeployed=st.booleans(),
        status_live=st.booleans(),
    )
    def test_fusion_policy_never_merges(
        self,
        paths: list[str],
        test_green: bool,
        secrets_green: bool,
        verification: str,
        posted: bool,
        up_to_date: bool,
        verdict: str,
        destructive: bool,
        rollback: bool,
        actor: str,
        switch: str | None,
        redeployed: bool,
        status_live: bool,
    ) -> None:
        request = FusionPolicyRequest(
            paths=tuple(paths),
            observations=FusionObservations(
                test_green=test_green,
                secrets_green=secrets_green,
                verification=verification,
                posted_by_expected_app=posted,
                up_to_date=up_to_date,
                verdict=verdict,
                head_sha="a" * 40,
                observed_sha="a" * 40,
            ),
            constraints=FusionConstraints(
                destructive_migration=destructive,
                rollback_possible=rollback,
                actor=actor,
                switch=switch,
                redeployed=redeployed,
                status_live=status_live,
            ),
        )
        decision = evaluate_fusion_policy(request)
        self.assertIs(decision.merges, False)
        self.assertIs(decision.conditions_met, decision.reasons == ())

    @settings(
        max_examples=60,
        deadline=None,
        suppress_health_check=[HealthCheck.differing_executors],
    )
    @given(paths=st.lists(_PATH, min_size=1, max_size=4))
    def test_qualification_never_auto_merges(self, paths: list[str]) -> None:
        decision = qualify_demand(tuple(paths), policy=AutonomyPolicy())
        self.assertIs(decision.auto_mergeable, False)
        self.assertIs(decision.merges_automatically, False)
        self.assertIn(decision.kind, {"gouvernance", "standard"})


if __name__ == "__main__":
    unittest.main()
