"""Harnais d'exécution : routage par étiquette et transport injecté.

Aucun serveur, aucun client de forge et aucune attente ne sont créés ici.
"""

from brain_core.harnais.adapter import HarnessExecutionAdapter
from brain_core.harnais.errors import HarnessError, HarnessRefusedError
from brain_core.harnais.port import (
    Authorization,
    AuthorAssignment,
    AuthorRoute,
    HarnessPort,
    HarnessResult,
    ReviewerAssignment,
    Runtime,
    RuntimeStatus,
    Task,
)
from brain_core.harnais.transport import CursorTransport
from brain_core.harnais.routing import (
    DEFAULT_HARNESS_ID,
    DEFAULT_HARNESS_KEY,
    DIFFICULTY_MARK,
    DIFFICULT_CONTEXT,
    DIFFICULT_EFFORT,
    DIFFICULT_MODEL,
    HARNESS_LABEL_PREFIX,
    ORDINARY_PROFILE,
    author_route,
    read_default_harness,
    resolve_harness_id,
    validate_known,
)

__all__ = [
    "Authorization",
    "AuthorAssignment",
    "CursorTransport",
    "AuthorRoute",
    "DEFAULT_HARNESS_ID",
    "DEFAULT_HARNESS_KEY",
    "DIFFICULTY_MARK",
    "DIFFICULT_CONTEXT",
    "DIFFICULT_EFFORT",
    "DIFFICULT_MODEL",
    "HARNESS_LABEL_PREFIX",
    "HarnessError",
    "HarnessExecutionAdapter",
    "HarnessPort",
    "HarnessRefusedError",
    "HarnessResult",
    "ORDINARY_PROFILE",
    "ReviewerAssignment",
    "Runtime",
    "RuntimeStatus",
    "Task",
    "author_route",
    "read_default_harness",
    "resolve_harness_id",
    "validate_known",
]
