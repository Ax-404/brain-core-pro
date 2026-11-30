"""Commande de lecture périodique, puis un tick par lecture non arrêtée.

La forge est injectée. La commande n'ouvre pas de transport, n'écrit pas
en base, n'applique pas de migration et ne ferme pas d'issue. Sans
adaptateur, l'orchestrateur conserve l'adaptateur nul.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta

from brain_core.forge.ports import Forge
from brain_core.lecture import (
    DEFAULT_READ_INTERVAL,
    CycleReading,
    HaltCause,
    InvalidLectureError,
    read_once,
    sleep_for,
)
from brain_core.orchestrateur import Orchestrateur, TickResult


@dataclass(frozen=True)
class LectureCommandResult:
    """Lectures jusqu'à l'arrêt, et un tick pour chaque lecture qui continue."""

    interval: timedelta
    halted: bool
    halt_cause: HaltCause | None
    cycles: tuple[CycleReading, ...]
    ticks: tuple[TickResult, ...]

    def __post_init__(self) -> None:
        if not isinstance(self.interval, timedelta) or self.interval <= timedelta(0):
            raise InvalidLectureError(
                "L'intervalle de lecture doit être un timedelta strictement positif."
            )
        if not isinstance(self.cycles, tuple) or not self.cycles:
            raise InvalidLectureError(
                "La commande rend au moins la lecture qui l'arrête."
            )
        if not all(isinstance(cycle, CycleReading) for cycle in self.cycles):
            raise InvalidLectureError(
                "La commande rend des lectures déjà produites."
            )
        if any(cycle.halted for cycle in self.cycles[:-1]) or not self.cycles[-1].halted:
            raise InvalidLectureError("Une lecture arrêtée ne continue pas.")
        if not isinstance(self.ticks, tuple) or len(self.ticks) != len(self.cycles) - 1:
            raise InvalidLectureError(
                "Un tick suit chaque lecture qui n'est pas un arrêt."
            )
        if not all(isinstance(tick, TickResult) for tick in self.ticks):
            raise InvalidLectureError("Chaque passage rend un résultat de tick.")
        if not self.halted or self.halt_cause is not self.cycles[-1].halt_cause:
            raise InvalidLectureError(
                "L'arrêt de la commande est celui de la dernière lecture."
            )


def run(
    forge: Forge,
    *,
    repository: str,
    interval: timedelta | None = None,
    sleep: Callable[[timedelta], None] | None = None,
    clock: Callable[[], datetime] | None = None,
    authorized_authors: Sequence[str] | None = None,
    adapter: object | None = None,
) -> LectureCommandResult:
    """Lit, passe le cycle à l'orchestrateur, attend, puis relit.

    L'intervalle par défaut est celui de la lecture déjà en place. L'attente
    reçoit exactement cette durée, ou celle qui a été donnée. Une lecture
    arrêtée ne produit pas de tick et termine la commande.
    """
    pause = DEFAULT_READ_INTERVAL if interval is None else interval
    if not isinstance(pause, timedelta) or pause <= timedelta(0):
        raise InvalidLectureError(
            "L'intervalle de lecture doit être un timedelta strictement positif."
        )
    if sleep is None:
        sleeper: Callable[[timedelta], None] = sleep_for
    elif not callable(sleep):
        raise InvalidLectureError("L'attente doit être appelable.")
    else:
        sleeper = sleep
    if clock is not None and not callable(clock):
        raise InvalidLectureError("L'horloge doit être appelable.")

    orchestrateur = Orchestrateur(
        repository=repository,
        adapter=adapter,
        clock=clock,
        authorized_authors=authorized_authors,
    )
    cycles: list[CycleReading] = []
    ticks: list[TickResult] = []
    while True:
        cycle = read_once(
            forge,
            repository=repository,
            clock=clock,
            authorized_authors=authorized_authors,
        )
        cycles.append(cycle)
        if cycle.halted:
            break
        ticks.append(orchestrateur.tick(cycle))
        sleeper(pause)

    last = cycles[-1]
    return LectureCommandResult(
        interval=pause,
        halted=last.halted,
        halt_cause=last.halt_cause,
        cycles=tuple(cycles),
        ticks=tuple(ticks),
    )


def main(
    forge: Forge | None = None,
    *,
    repository: str | None = None,
    interval: timedelta | None = None,
    sleep: Callable[[timedelta], None] | None = None,
    clock: Callable[[], datetime] | None = None,
    authorized_authors: Sequence[str] | None = None,
    adapter: object | None = None,
) -> None:
    """Point d'entrée installable. Sans forge injectée, aucun appel n'est fait."""
    if forge is None or repository is None:
        raise SystemExit(2)
    run(
        forge,
        repository=repository,
        interval=interval,
        sleep=sleep,
        clock=clock,
        authorized_authors=authorized_authors,
        adapter=adapter,
    )
