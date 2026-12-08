"""Disjoncteur de lancement branché sur l'interrupteur déjà présent.

Après des échecs consécutifs d'exécution, l'interrupteur s'enclenche et
refuse les nouveaux lancements. La lecture et le tick ne s'arrêtent pas.
L'état est en mémoire : un redémarrage repart fermé. Le délai d'ouverture
est l'intervalle de lecture déjà injecté. Le seuil est une constante :
aucune variable d'environnement ne le porte, le dépôt n'en avait pas.
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta

from brain_core.autonomy import AutonomyLevel, Interrupteur, interrupteur_level
from brain_core.contracts.execution import ExecutionResult, ExecutionStatus
from brain_core.garde import GuardDecision


_LOG = logging.getLogger("brain_core.disjoncteur")
CONSECUTIVE_FAILURES = 3
_REFERENCE = "disjoncteur"
_CLOSED = "fermé"
_OPEN = "ouvert"
_HALF = "demi-ouvert"
_TERMINAL = frozenset(
    {ExecutionStatus.SUCCEEDED, ExecutionStatus.NOOP, ExecutionStatus.SKIPPED}
)


class DisjoncteurError(Exception):
    """Seuil ou instant illisible. Le message ne reprend pas la valeur."""


class Disjoncteur:
    """Compte les échecs et pilote l'interrupteur de la boucle."""

    def __init__(self, *, open_for: timedelta, limit: int = CONSECUTIVE_FAILURES) -> None:
        if not isinstance(open_for, timedelta) or open_for <= timedelta(0):
            raise DisjoncteurError("Le délai du disjoncteur est illisible.")
        if type(limit) is not int or limit < 1:
            raise DisjoncteurError("Le seuil du disjoncteur est illisible.")
        self._open_for = open_for
        self._limit = limit
        self._interrupteur = Interrupteur()
        self._state = _CLOSED
        self._failures = 0
        self._opened_at: datetime | None = None
        self._probe = False

    @property
    def state(self) -> str:
        return self._state

    @property
    def interrupteur(self) -> Interrupteur:
        return self._interrupteur

    def gate(self, now: datetime, issue_number: int) -> GuardDecision | None:
        """Refuse un nouveau lancement lorsque l'interrupteur est enclenché."""
        self._expire(now)
        if type(issue_number) is not int or issue_number <= 0:
            raise DisjoncteurError("Le disjoncteur est illisible.")
        if not self._blocks():
            return None
        return GuardDecision(
            outcome="stopped",
            reason="disjoncteur",
            issue_number=issue_number,
        )

    def arm(self) -> None:
        """Retient l'unique essai admis en demi-ouvert."""
        if self._state == _HALF:
            self._probe = True

    def observe_result(self, result: ExecutionResult | None, *, now: datetime) -> None:
        """Compte un résultat d'exécution. Une tâche en cours ne compte pas."""
        self._expire(now)
        if result is None or result.in_progress:
            return
        if result.status is ExecutionStatus.FAILED:
            self._fail(now)
            return
        if result.status in _TERMINAL:
            self._succeed()

    def _blocks(self) -> bool:
        level = interrupteur_level(self._interrupteur)
        if (
            not self._interrupteur.engaged
            or level is not AutonomyLevel.A0
            or self._state == _CLOSED
        ):
            return False
        if self._state == _HALF and not self._probe:
            return False
        return True

    def _fail(self, now: datetime) -> None:
        if self._state == _HALF:
            self._open(now)
            return
        if self._state == _OPEN:
            return
        self._failures += 1
        if self._failures >= self._limit:
            self._open(now)

    def _succeed(self) -> None:
        self._failures = 0
        if self._state == _CLOSED:
            return
        self._close()

    def _open(self, now: datetime) -> None:
        self._interrupteur = Interrupteur(engaged=True, reference=_REFERENCE)
        self._state = _OPEN
        self._opened_at = now
        self._probe = False
        _log(_OPEN)

    def _close(self) -> None:
        self._interrupteur = Interrupteur()
        self._state = _CLOSED
        self._opened_at = None
        self._probe = False
        self._failures = 0
        _log(_CLOSED)

    def _expire(self, now: datetime) -> None:
        _require_now(now)
        opened = self._opened_at
        if self._state != _OPEN or opened is None or now < opened + self._open_for:
            return
        self._state = _HALF
        self._probe = False
        _log(_HALF)


def _require_now(now: datetime) -> None:
    if not isinstance(now, datetime) or now.tzinfo is None or now.tzinfo.utcoffset(now) is None:
        raise DisjoncteurError("L'instant du disjoncteur est illisible.")


def _log(state: str) -> None:
    _LOG.warning("event=disjoncteur etat=%s", state)
