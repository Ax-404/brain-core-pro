"""Mise en production.

Une preuve « staging validé » est exigée. Elle ne remplace pas le oui écrit
du propriétaire : les deux sont nécessaires, et aucun des deux ne suffit seul.
Cette fonction ne met rien en production.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from brain_core.autonomy.errors import InvalidAutonomyError
from brain_core.autonomy.policy import AutonomyPolicy, decide_tier
from brain_core.autonomy.proofs import STAGING_VALIDATED_KIND, ReferencedProof
from brain_core.autonomy.validation import require_reason_tuple, require_strict_bool


@dataclass(frozen=True)
class ProductionDecision:
    """Décision d'entrée en production. Rien n'est déployé ici."""

    allowed: bool = False
    deploys: Literal[False] = False
    reasons: tuple[str, ...] = ()
    deploy_permitted: bool = False

    def __post_init__(self) -> None:
        require_strict_bool(self.allowed, field_name="allowed")
        require_strict_bool(self.deploy_permitted, field_name="deploy_permitted")
        if self.deploys is not False:
            raise InvalidAutonomyError("Ce domaine ne met rien en production.")
        require_reason_tuple(self.reasons)
        if self.allowed and self.reasons:
            raise InvalidAutonomyError(
                "Une décision autorisée ne peut pas porter de motifs de refus."
            )
        if self.deploy_permitted and (self.reasons or not self.allowed):
            raise InvalidAutonomyError(
                "Une décision de déploiement permise ne porte pas de refus."
            )


def evaluate_production(
    proofs: tuple[ReferencedProof, ...] = (),
    *,
    owner_written_yes: bool = False,
    policy: AutonomyPolicy | None = None,
    paths: tuple[str, ...] = (),
) -> ProductionDecision:
    """Exige la preuve « staging validé » et le oui écrit, sans déployer.

    Sans politique injectée, le constat des preuves reste celui déjà écrit.
    Avec une politique, A2 ou A3 hors zone permet la décision. A0 et A1
    la refusent. L'exécution reste fausse.
    """
    if not isinstance(proofs, tuple) or not all(
        isinstance(item, ReferencedProof) for item in proofs
    ):
        raise InvalidAutonomyError(
            "Les preuves doivent être un tuple de ReferencedProof."
        )
    require_strict_bool(owner_written_yes, field_name="owner_written_yes")
    if policy is not None and not isinstance(policy, AutonomyPolicy):
        raise InvalidAutonomyError(
            "La politique doit être une instance d'AutonomyPolicy."
        )

    reasons: list[str] = []
    if not any(proof.kind == STAGING_VALIDATED_KIND for proof in proofs):
        reasons.append("staging_validated_missing")
    if not owner_written_yes:
        reasons.append("owner_written_yes_missing")
    chosen = policy if policy is not None else AutonomyPolicy()
    tier = decide_tier(chosen, paths, owner_written_yes=owner_written_yes)
    if policy is None:
        return ProductionDecision(
            allowed=len(reasons) == 0,
            deploys=False,
            reasons=tuple(reasons),
            deploy_permitted=False,
        )
    for reason in tier.reasons:
        if reason not in reasons:
            reasons.append(reason)
    permitted = tier.deploy_permitted and not reasons
    return ProductionDecision(
        allowed=permitted,
        deploys=False,
        reasons=tuple(reasons),
        deploy_permitted=permitted,
    )
