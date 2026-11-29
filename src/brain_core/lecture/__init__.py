"""Lecture périodique des issues ouvertes.

La durée entre deux lectures est injectée. Le module n'ouvre aucun port,
ne crée pas de client et n'écrit rien sur la forge.
"""

from brain_core.lecture.errors import (
    ForgeReadError,
    InvalidLectureError,
    LectureError,
)
from brain_core.lecture.reader import (
    DEFAULT_READ_INTERVAL,
    READ_FAILURE_MESSAGE,
    CycleReading,
    HaltCause,
    PeriodicReadingResult,
    QualifiedIssue,
    default_clock,
    read_once,
    run_periodic_reading,
    sleep_for,
)

__all__ = [
    "DEFAULT_READ_INTERVAL",
    "READ_FAILURE_MESSAGE",
    "CycleReading",
    "ForgeReadError",
    "HaltCause",
    "InvalidLectureError",
    "LectureError",
    "PeriodicReadingResult",
    "QualifiedIssue",
    "default_clock",
    "read_once",
    "run_periodic_reading",
    "sleep_for",
]
