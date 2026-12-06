"""Réexport du constat. L'implémentation est dans l'autonomie.

La politique chargée, le garde-fou et la commande appellent
``evaluate_fusion_policy``. Ce module ne fusionne pas.
"""

from brain_core.autonomy.fusion_policy import (
    ACTOR,
    SWITCH_NAME,
    SWITCH_ON,
    FusionConstraints,
    FusionObservations,
    FusionPolicyDecision,
    FusionPolicyError,
    FusionPolicyRequest,
    absent_fusion_request,
    evaluate_fusion_policy,
    switch_value,
)

__all__ = [
    "ACTOR",
    "SWITCH_NAME",
    "SWITCH_ON",
    "FusionConstraints",
    "FusionObservations",
    "FusionPolicyDecision",
    "FusionPolicyError",
    "FusionPolicyRequest",
    "absent_fusion_request",
    "evaluate_fusion_policy",
    "switch_value",
]
