"""Preuves obligatoirement référencées.

Une preuve sans référence n'existe pas. La référence est un identifiant
opaque : ce module ne résout aucune adresse.
"""

from __future__ import annotations

from dataclasses import dataclass

from brain_core.autonomy.validation import (
    require_non_empty_str,
    require_opaque_reference,
)


STAGING_VALIDATED_KIND = "staging validé"


@dataclass(frozen=True)
class ReferencedProof:
    """Preuve nommée par une référence obligatoire."""

    reference: str
    kind: str
    summary: str

    def __post_init__(self) -> None:
        require_opaque_reference(self.reference, field_name="reference")
        require_non_empty_str(self.kind, field_name="kind")
        require_non_empty_str(self.summary, field_name="summary")
