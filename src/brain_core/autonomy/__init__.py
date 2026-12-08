"""Autonomie hors réseau : paliers, contraintes et garde-fous.

Aucun appel réseau et aucune fusion ne sont effectués ici.
Le départ est le palier A0. Une montée n'est jamais appliquée par ce module.
"""

from brain_core.autonomy.circuit import Interrupteur, interrupteur_level
from brain_core.autonomy.effective import EffectiveLevel, effective_level
from brain_core.autonomy.errors import AutonomyError, InvalidAutonomyError
from brain_core.autonomy.incidents import Incident, incident_level
from brain_core.autonomy.levels import (
    DEFAULT_AUTONOMY_LEVEL,
    UNCONSTRAINED_LEVEL,
    AutonomyLevel,
    level_rank,
    lowest_level,
)
from brain_core.autonomy.merge_guard import (
    ActorRole,
    MergeActor,
    MergeGuardDecision,
    evaluate_merge_guard,
)
from brain_core.autonomy.mission import MissionLaunchDecision, evaluate_mission_launch
from brain_core.autonomy.observation import (
    OBSERVATION_MIN_DAYS,
    OBSERVATION_MIN_MERGES,
    GovernancePullRequest,
    LevelRiseDecision,
    LevelRiseRequest,
    ObservedMerge,
    evaluate_level_rise,
)
from brain_core.autonomy.policy import AutonomyPolicy, parse_policy
from brain_core.autonomy.production import ProductionDecision, evaluate_production
from brain_core.autonomy.proofs import STAGING_VALIDATED_KIND, ReferencedProof

__all__ = [
    "ActorRole",
    "AutonomyError",
    "AutonomyLevel",
    "AutonomyPolicy",
    "DEFAULT_AUTONOMY_LEVEL",
    "EffectiveLevel",
    "GovernancePullRequest",
    "Incident",
    "Interrupteur",
    "InvalidAutonomyError",
    "LevelRiseDecision",
    "LevelRiseRequest",
    "MergeActor",
    "MergeGuardDecision",
    "MissionLaunchDecision",
    "OBSERVATION_MIN_DAYS",
    "OBSERVATION_MIN_MERGES",
    "ObservedMerge",
    "ProductionDecision",
    "ReferencedProof",
    "STAGING_VALIDATED_KIND",
    "UNCONSTRAINED_LEVEL",
    "effective_level",
    "evaluate_level_rise",
    "evaluate_merge_guard",
    "evaluate_mission_launch",
    "evaluate_production",
    "incident_level",
    "interrupteur_level",
    "level_rank",
    "lowest_level",
    "parse_policy",
]
