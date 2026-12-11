"""Tests hors réseau des garde-fous, de l'observation et de la production."""

from __future__ import annotations

import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from brain_core.autonomy import (
    STAGING_VALIDATED_KIND,
    ActorRole,
    AutonomyLevel,
    AutonomyPolicy,
    Interrupteur,
    GovernancePullRequest,
    Incident,
    InvalidAutonomyError,
    LevelRiseDecision,
    LevelRiseRequest,
    MergeActor,
    MergeGuardDecision,
    MissionLaunchDecision,
    ObservedMerge,
    ProductionDecision,
    ReferencedProof,
    evaluate_level_rise,
    evaluate_merge_guard,
    evaluate_mission_launch,
    evaluate_production,
)


UTC = timezone.utc
START = datetime(2026, 1, 1, tzinfo=UTC)


def _merges(
    origin: datetime,
    count: int = 10,
    *,
    step: timedelta = timedelta(hours=1),
    prefix: str = "fusion",
) -> tuple[ObservedMerge, ...]:
    return tuple(
        ObservedMerge(
            reference=f"{prefix}-{index:02d}",
            at=origin + step * index,
        )
        for index in range(count)
    )


def _governance(reference: str = "gouvernance-palier", approved: bool = True) -> GovernancePullRequest:
    return GovernancePullRequest(reference=reference, owner_approved=approved)


def _rise(
    *,
    current: AutonomyLevel = AutonomyLevel.A0,
    requested: AutonomyLevel = AutonomyLevel.A1,
    started: datetime = START,
    evaluated: datetime | None = None,
    merges: tuple[ObservedMerge, ...] | None = None,
    governance: GovernancePullRequest | None = None,
    include_governance: bool = True,
) -> LevelRiseRequest:
    if evaluated is None:
        evaluated = started + timedelta(days=3)
    if merges is None:
        merges = _merges(started)
    if include_governance and governance is None:
        governance = _governance()
    return LevelRiseRequest(
        current_level=current,
        requested_level=requested,
        observation_started_at=started,
        evaluated_at=evaluated,
        merges=merges,
        governance_pull_request=governance,
    )


class TestMergeGuard(unittest.TestCase):
    def test_agent_never_merges_even_with_a_written_yes(self) -> None:
        agent = MergeActor(role=ActorRole.AGENT, name="agent-boucle")
        decision = evaluate_merge_guard(
            agent,
            owner_written_yes=True,
            automatic=False,
            policy=AutonomyPolicy(),
        )
        self.assertFalse(decision.allowed)
        self.assertEqual(decision.reasons, ("agent_cannot_merge",))
        self.assertIs(decision.agent_may_merge, False)
        self.assertIs(decision.merges_automatically, False)

    def test_automatic_merge_is_refused_for_every_actor(self) -> None:
        owner = MergeActor(role=ActorRole.OWNER, name="proprietaire")
        agent = MergeActor(role=ActorRole.AGENT, name="agent-boucle")
        owner_decision = evaluate_merge_guard(
            owner,
            owner_written_yes=True,
            automatic=True,
        )
        agent_decision = evaluate_merge_guard(agent, automatic=True)
        self.assertEqual(owner_decision.reasons, ("automatic_merge_forbidden",))
        self.assertEqual(
            agent_decision.reasons,
            ("automatic_merge_forbidden", "agent_cannot_merge"),
        )
        self.assertIs(owner_decision.merges_automatically, False)
        self.assertIs(agent_decision.agent_may_merge, False)

    def test_owner_still_needs_a_written_yes_and_no_merge_is_performed(self) -> None:
        owner = MergeActor(role=ActorRole.OWNER, name="proprietaire")
        refused = evaluate_merge_guard(owner)
        self.assertFalse(refused.allowed)
        self.assertEqual(refused.reasons, ("owner_written_yes_missing",))

        accepted = evaluate_merge_guard(owner, owner_written_yes=True)
        self.assertTrue(accepted.allowed)
        self.assertEqual(accepted.reasons, ())
        self.assertIs(accepted.agent_may_merge, False)
        self.assertIs(accepted.merges_automatically, False)
        self.assertIs(AutonomyPolicy().level, AutonomyLevel.A0)

    def test_guard_rejects_invalid_flags_and_forced_permissions(self) -> None:
        owner = MergeActor(role=ActorRole.OWNER, name="proprietaire")
        with self.assertRaises(InvalidAutonomyError):
            evaluate_merge_guard(owner, owner_written_yes=1)  # type: ignore[arg-type]
        with self.assertRaises(InvalidAutonomyError):
            evaluate_merge_guard("agent")  # type: ignore[arg-type]
        with self.assertRaises(InvalidAutonomyError):
            MergeActor(role="agent", name="agent-boucle")  # type: ignore[arg-type]
        with self.assertRaises(InvalidAutonomyError):
            MergeGuardDecision(allowed=False, agent_may_merge=True)  # type: ignore[arg-type]
        with self.assertRaises(InvalidAutonomyError):
            MergeGuardDecision(allowed=False, merges_automatically=True)  # type: ignore[arg-type]
        self.assertFalse(MergeGuardDecision().allowed)


class TestMissionLaunch(unittest.TestCase):
    def test_launch_stays_a0_when_the_effective_level_is_higher(self) -> None:
        decision = evaluate_mission_launch(AutonomyPolicy(level=AutonomyLevel.A3))
        self.assertIs(decision.level, AutonomyLevel.A0)
        self.assertIs(decision.effective, AutonomyLevel.A3)
        self.assertIs(decision.promoted, False)

    def test_launch_stays_a0_when_an_incident_or_circuit_lowers_the_ceiling(self) -> None:
        incident = Incident(
            reference="incident-lancement",
            ceiling=AutonomyLevel.A1,
            summary="Plafond abaissé.",
        )
        with_incident = evaluate_mission_launch(
            AutonomyPolicy(level=AutonomyLevel.A3),
            incidents=(incident,),
        )
        self.assertIs(with_incident.level, AutonomyLevel.A0)
        self.assertIs(with_incident.effective, AutonomyLevel.A1)

        with_circuit = evaluate_mission_launch(
            AutonomyPolicy(level=AutonomyLevel.A2),
            interrupteur=Interrupteur(engaged=True, reference="interrupteur-lancement"),
        )
        self.assertIs(with_circuit.level, AutonomyLevel.A0)
        self.assertIs(with_circuit.effective, AutonomyLevel.A0)
        self.assertIs(with_circuit.promoted, False)

    def test_launch_decision_cannot_leave_a0(self) -> None:
        with self.assertRaises(InvalidAutonomyError):
            MissionLaunchDecision(level=AutonomyLevel.A1, effective=AutonomyLevel.A1)
        with self.assertRaises(InvalidAutonomyError):
            MissionLaunchDecision(
                level=AutonomyLevel.A0,
                effective=AutonomyLevel.A0,
                promoted=True,  # type: ignore[arg-type]
            )


class TestObservation(unittest.TestCase):
    def test_one_step_with_separate_approved_governance_is_admissible(self) -> None:
        for current, requested in (
            (AutonomyLevel.A0, AutonomyLevel.A1),
            (AutonomyLevel.A1, AutonomyLevel.A2),
            (AutonomyLevel.A2, AutonomyLevel.A3),
        ):
            with self.subTest(current=current, requested=requested):
                decision = evaluate_level_rise(
                    _rise(current=current, requested=requested)
                )
                self.assertTrue(decision.eligible)
                self.assertEqual(decision.reasons, ())
                self.assertIs(decision.applied, False)
                self.assertIs(decision.granted_level, current)
                self.assertIs(decision.requested_level, requested)

    def test_edge_merges_with_approved_governance_are_admissible(self) -> None:
        evaluated = START + timedelta(days=3)
        merges = _merges(START, count=8, step=timedelta(hours=1)) + (
            ObservedMerge(reference="fusion-debut", at=START),
            ObservedMerge(reference="fusion-fin", at=evaluated),
        )
        decision = evaluate_level_rise(
            _rise(evaluated=evaluated, merges=merges)
        )
        self.assertTrue(decision.eligible)
        self.assertEqual(decision.reasons, ())
        self.assertIs(decision.applied, False)
        self.assertIs(decision.granted_level, decision.current_level)

    def test_old_merges_with_approved_governance_are_admissible(self) -> None:
        old = _merges(START - timedelta(days=40), prefix="ancienne")
        decision = evaluate_level_rise(
            _rise(
                started=START,
                evaluated=START + timedelta(days=3),
                merges=old,
            )
        )
        self.assertTrue(decision.eligible)
        self.assertEqual(decision.reasons, ())
        self.assertIs(decision.applied, False)
        self.assertIs(decision.granted_level, decision.current_level)

    def test_short_span_with_approved_governance_is_admissible(self) -> None:
        decision = evaluate_level_rise(
            _rise(evaluated=START + timedelta(hours=1))
        )
        self.assertTrue(decision.eligible)
        self.assertEqual(decision.reasons, ())
        self.assertIs(decision.applied, False)
        self.assertIs(decision.granted_level, decision.current_level)

    def test_nine_merges_with_approved_governance_are_admissible(self) -> None:
        decision = evaluate_level_rise(_rise(merges=_merges(START, count=9)))
        self.assertTrue(decision.eligible)
        self.assertEqual(decision.reasons, ())
        self.assertIs(decision.applied, False)
        self.assertIs(decision.granted_level, decision.current_level)

    def test_a_merge_outside_the_former_window_does_not_refuse(self) -> None:
        inside = _merges(START, count=9)
        outside = ObservedMerge(
            reference="fusion-dehors",
            at=START - timedelta(microseconds=1),
        )
        decision = evaluate_level_rise(_rise(merges=inside + (outside,)))
        self.assertTrue(decision.eligible)
        self.assertEqual(decision.reasons, ())
        self.assertIs(decision.applied, False)
        self.assertIs(decision.granted_level, decision.current_level)

    def test_rise_requires_a_separate_approved_governance_pull_request(self) -> None:
        missing = evaluate_level_rise(_rise(include_governance=False))
        self.assertEqual(missing.reasons, ("governance_pull_request_missing",))
        self.assertIs(missing.applied, False)

        unapproved = evaluate_level_rise(
            _rise(governance=_governance(approved=False))
        )
        self.assertEqual(
            unapproved.reasons,
            ("governance_pull_request_not_approved",),
        )

        shared = _merges(START, count=10) + (
            ObservedMerge(
                reference="gouvernance-palier",
                at=START - timedelta(days=1),
            ),
        )
        not_separate = evaluate_level_rise(
            _rise(merges=shared, governance=_governance())
        )
        self.assertIn("governance_pull_request_not_separate", not_separate.reasons)
        self.assertIs(not_separate.granted_level, AutonomyLevel.A0)

    def test_a0_to_a2_is_rise_skips_level_and_the_policy_stays(self) -> None:
        root = Path(__file__).resolve().parents[1]
        copies = (
            root / "docs" / "politique-autonomie.yml",
            root / "src" / "brain_core" / "politique-autonomie.yml",
        )
        before = tuple(path.read_bytes() for path in copies)
        request = _rise(current=AutonomyLevel.A0, requested=AutonomyLevel.A2)
        self.assertEqual(len(request.merges), 10)
        self.assertGreaterEqual(
            request.evaluated_at - request.observation_started_at,
            timedelta(days=3),
        )
        decision = evaluate_level_rise(request)
        self.assertEqual(decision.reasons, ("rise_skips_level",))
        self.assertIs(decision.applied, False)
        self.assertIs(decision.eligible, False)
        self.assertIs(decision.granted_level, decision.current_level)
        self.assertIs(decision.granted_level, AutonomyLevel.A0)
        self.assertEqual(tuple(path.read_bytes() for path in copies), before)
        for payload in before:
            text = payload.decode("utf-8")
            self.assertIn("auto_merge: false", text)
            self.assertIn("palier_par_defaut: A0", text)
            self.assertIn("code: A1", text)
            self.assertIn("merge: A2", text)
            for action in (
                "issue",
                "approve",
                "deploy",
                "policy_change",
                "scope_change",
                "mission_launch",
            ):
                self.assertIn(f"{action}: A0", text)
            self.assertNotIn("A3", text)

    def test_a0_to_a1_can_be_eligible_without_being_applied(self) -> None:
        decision = evaluate_level_rise(
            _rise(current=AutonomyLevel.A0, requested=AutonomyLevel.A1)
        )
        self.assertTrue(decision.eligible)
        self.assertEqual(decision.reasons, ())
        self.assertIs(decision.applied, False)
        self.assertIs(decision.granted_level, AutonomyLevel.A0)

    def test_only_one_step_can_be_eligible_and_it_is_never_applied(self) -> None:
        skipped = evaluate_level_rise(_rise(requested=AutonomyLevel.A2))
        self.assertEqual(skipped.reasons, ("rise_skips_level",))
        self.assertIs(skipped.applied, False)
        self.assertIs(skipped.granted_level, AutonomyLevel.A0)

        same = evaluate_level_rise(
            _rise(current=AutonomyLevel.A1, requested=AutonomyLevel.A1)
        )
        self.assertIn("not_a_rise", same.reasons)
        downward = evaluate_level_rise(
            _rise(current=AutonomyLevel.A2, requested=AutonomyLevel.A1)
        )
        self.assertIn("not_a_rise", downward.reasons)
        self.assertIs(downward.granted_level, AutonomyLevel.A2)

        with self.assertRaises(InvalidAutonomyError):
            LevelRiseDecision(
                current_level=AutonomyLevel.A0,
                requested_level=AutonomyLevel.A1,
                granted_level=AutonomyLevel.A1,
                eligible=True,
                applied=False,
            )
        with self.assertRaises(InvalidAutonomyError):
            LevelRiseDecision(
                current_level=AutonomyLevel.A0,
                requested_level=AutonomyLevel.A1,
                granted_level=AutonomyLevel.A0,
                eligible=True,
                applied=True,  # type: ignore[arg-type]
            )

    def test_observation_rejects_invalid_evidence(self) -> None:
        with self.assertRaises(InvalidAutonomyError):
            _rise(merges=_merges(START, count=2, prefix="double") + _merges(START, count=2, prefix="double"))
        with self.assertRaises(InvalidAutonomyError):
            ObservedMerge(reference="fusion-naive", at=datetime(2026, 1, 1))
        with self.assertRaises(InvalidAutonomyError):
            ObservedMerge(reference="nota://fusion", at=START)
        with self.assertRaises(InvalidAutonomyError):
            _rise(evaluated=START - timedelta(seconds=1), merges=())
        with self.assertRaises(InvalidAutonomyError):
            GovernancePullRequest(reference="   ", owner_approved=True)
        with self.assertRaises(InvalidAutonomyError):
            evaluate_level_rise("demande")  # type: ignore[arg-type]


class TestProduction(unittest.TestCase):
    def _staging(self, reference: str = "preuve-staging-1") -> ReferencedProof:
        return ReferencedProof(
            reference=reference,
            kind=STAGING_VALIDATED_KIND,
            summary="Staging contrôlé.",
        )

    def test_staging_proof_does_not_replace_the_owner_written_yes(self) -> None:
        staging_only = evaluate_production((self._staging(),), owner_written_yes=False)
        self.assertFalse(staging_only.allowed)
        self.assertEqual(staging_only.reasons, ("owner_written_yes_missing",))
        self.assertIs(staging_only.deploys, False)

        yes_only = evaluate_production((), owner_written_yes=True)
        self.assertFalse(yes_only.allowed)
        self.assertEqual(yes_only.reasons, ("staging_validated_missing",))
        self.assertIs(yes_only.deploys, False)

        other_kind = ReferencedProof(
            reference="preuve-autre",
            kind="staging valide",
            summary="Libellé différent.",
        )
        near_miss = evaluate_production((other_kind,), owner_written_yes=True)
        self.assertEqual(near_miss.reasons, ("staging_validated_missing",))

        refused = evaluate_production()
        self.assertEqual(
            refused.reasons,
            ("staging_validated_missing", "owner_written_yes_missing"),
        )

    def test_both_conditions_allow_the_decision_without_deploying(self) -> None:
        decision = evaluate_production((self._staging(),), owner_written_yes=True)
        self.assertTrue(decision.allowed)
        self.assertEqual(decision.reasons, ())
        self.assertIs(decision.deploys, False)

    def test_proofs_must_be_referenced_and_flags_must_be_booleans(self) -> None:
        with self.assertRaises(InvalidAutonomyError):
            ReferencedProof(reference="  ", kind=STAGING_VALIDATED_KIND, summary="Vide.")
        with self.assertRaises(InvalidAutonomyError):
            ReferencedProof(reference="preuve-1", kind="   ", summary="Type vide.")
        with self.assertRaises(InvalidAutonomyError):
            ReferencedProof(
                reference="nota://preuve",
                kind=STAGING_VALIDATED_KIND,
                summary="Adresse refusée.",
            )
        with self.assertRaises(InvalidAutonomyError):
            evaluate_production((self._staging(),), owner_written_yes="oui")  # type: ignore[arg-type]
        with self.assertRaises(InvalidAutonomyError):
            evaluate_production(("preuve",))  # type: ignore[arg-type]
        with self.assertRaises(InvalidAutonomyError):
            ProductionDecision(allowed=True, deploys=True)  # type: ignore[arg-type]
        self.assertFalse(ProductionDecision().allowed)
        self.assertIs(ProductionDecision().deploys, False)


if __name__ == "__main__":
    unittest.main()
