"""Mise en production.

Une preuve « staging validé » est exigée. Elle ne remplace pas le oui écrit
du propriétaire : les deux sont nécessaires, et aucun des deux ne suffit seul.
Cette fonction ne met rien en production.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from brain_core.autonomy.errors import InvalidAutonomyError
from brain_core.autonomy.proofs import STAGING_VALIDATED_KIND, ReferencedProof
from brain_core.autonomy.validation import require_reason_tuple, require_strict_bool


@dataclass(frozen=True)
class ProductionDecision:
    """Décision d'entrée en production. Rien n'est déployé ici."""

    allowed: bool = False
    deploys: Literal[False] = False
    reasons: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        require_strict_bool(self.allowed, field_name="allowed")
        if self.deploys is not False:
            raise InvalidAutonomyError("Ce domaine ne met rien en production.")
        require_reason_tuple(self.reasons)
        if self.allowed and self.reasons:
            raise InvalidAutonomyError(
                "Une décision autorisée ne peut pas porter de motifs de refus."
            )


def evaluate_production(
    proofs: tuple[ReferencedProof, ...] = (),
    *,
    owner_written_yes: bool = False,
) -> ProductionDecision:
    """Exige la preuve « staging validé » et le oui écrit, sans déployer."""
    if not isinstance(proofs, tuple) or not all(
        isinstance(item, ReferencedProof) for item in proofs
    ):
        raise InvalidAutonomyError(
            "Les preuves doivent être un tuple de ReferencedProof."
        )
    require_strict_bool(owner_written_yes, field_name="owner_written_yes")

    reasons: list[str] = []
    if not any(proof.kind == STAGING_VALIDATED_KIND for proof in proofs):
        reasons.append("staging_validated_missing")
    if not owner_written_yes:
        reasons.append("owner_written_yes_missing")
    return ProductionDecision(
        allowed=len(reasons) == 0,
        deploys=False,
        reasons=tuple(reasons),
    )
