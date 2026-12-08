"""Un tick d'orchestration à partir d'une lecture déjà qualifiée.

Le tick ne possède pas la boucle de cinq minutes et n'attend pas entre
les lectures. Le titre et le corps d'une issue restent des données :
ils ne deviennent ni une commande, ni une branche, ni une preuve.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from uuid import uuid4

from brain_core.garde import GuardDecision, IssueView, MemoryGuard
from brain_core.contracts import (
    STOP_LABEL,
    ExecutionRequest,
    ExecutionResult,
    ExecutionStatus,
    Mission,
    NullExecutionAdapter,
)
from brain_core.harnais.errors import HarnessRefusedError
from brain_core.lecture import CycleReading, HaltCause, read_once
from brain_core.orchestrateur.boucle import (
    LoopPhase,
    OpenLoop,
    advance,
    begin,
    loop_from_saved,
    loop_payload,
)
from brain_core.orchestrateur.errors import InvalidOrchestrateurError


class TickOutcome(StrEnum):
    """Issue d'un tick. Aucune valeur ne fusionne, ne déploie ni ne ferme."""

    HALTED = "halted"
    INACTIVE = "inactive"
    ACTIVATED = "activated"
    HELD = "held"


@dataclass(frozen=True)
class TickResult:
    """Décision d'un tick. L'exécution n'est présente que lors d'une activation."""

    read_at: datetime
    outcome: TickOutcome
    active: Mission | None
    waiting: tuple[Mission, ...]
    execution: ExecutionResult | None
    halt_cause: HaltCause | None = None
    phase: LoopPhase | None = None

    def __post_init__(self) -> None:
        _require_aware_datetime(self.read_at, field_name="read_at")
        if not isinstance(self.outcome, TickOutcome):
            raise InvalidOrchestrateurError("Le résultat du tick est invalide.")
        if self.active is not None and not isinstance(self.active, Mission):
            raise InvalidOrchestrateurError("La mission active est invalide.")
        if not isinstance(self.waiting, tuple) or not all(
            isinstance(mission, Mission) for mission in self.waiting
        ):
            raise InvalidOrchestrateurError(
                "Les missions en attente doivent être un tuple de missions."
            )
        if self.execution is not None and not isinstance(self.execution, ExecutionResult):
            raise InvalidOrchestrateurError("Le résultat d'exécution est invalide.")
        if self.halt_cause is not None and not isinstance(self.halt_cause, HaltCause):
            raise InvalidOrchestrateurError("La cause d'arrêt est invalide.")
        if self.phase is not None and not isinstance(self.phase, LoopPhase):
            raise InvalidOrchestrateurError("L'étape de boucle est invalide.")
        if self.outcome is TickOutcome.HALTED:
            if self.execution is not None or self.waiting:
                raise InvalidOrchestrateurError(
                    "Un tick arrêté ne lance rien et ne met aucune mission en attente."
                )
            if self.halt_cause is None:
                raise InvalidOrchestrateurError("Un tick arrêté nomme sa cause.")
            return
        if self.halt_cause is not None:
            raise InvalidOrchestrateurError(
                "Seul un tick arrêté porte une cause d'arrêt."
            )
        if self.outcome is TickOutcome.INACTIVE:
            if self.active is not None or self.waiting or self.execution is not None:
                raise InvalidOrchestrateurError(
                    "Un tick inactif n'a ni mission active ni exécution."
                )
            return
        if self.active is None:
            raise InvalidOrchestrateurError("Un tick actif désigne une mission.")
        active_key = _mission_key(self.active)
        if any(_mission_key(mission) == active_key for mission in self.waiting):
            raise InvalidOrchestrateurError(
                "La mission active ne figure pas parmi celles qui attendent."
            )
        if self.outcome is TickOutcome.HELD:
            if self.execution is not None:
                raise InvalidOrchestrateurError(
                    "Une mission déjà active n'est pas relancée."
                )
            return
        if self.outcome is not TickOutcome.ACTIVATED or self.execution is None:
            raise InvalidOrchestrateurError(
                "Une activation transmet la mission à l'adaptateur."
            )
        if _result_key(self.execution) != active_key:
            raise InvalidOrchestrateurError(
                "L'adaptateur doit répondre pour la mission activée."
            )

    @property
    def started(self) -> bool:
        """Vrai seulement lorsque ce tick vient d'activer une mission."""
        return self.outcome is TickOutcome.ACTIVATED

    @property
    def merges(self) -> bool:
        return False

    @property
    def deploys(self) -> bool:
        return False

    @property
    def comments(self) -> bool:
        return False

    @property
    def closes_issue(self) -> bool:
        return False


class Orchestrateur:
    """Choisit au plus une mission et la confie à l'adaptateur injecté.

    Sans adaptateur, l'implémentation nulle des contrats est utilisée.
    La forge et l'horloge ne servent que si le tick doit appeler
    ``read_once`` une fois. Un cycle déjà produit est consommé tel quel.
    """

    def __init__(
        self,
        *,
        repository: str,
        forge: object | None = None,
        adapter: object | None = None,
        clock: Callable[[], datetime] | None = None,
        authorized_authors: Sequence[str] | None = None,
        base_branch: str = "main",
        journal: object | None = None,
    ) -> None:
        if not isinstance(repository, str) or not repository.strip():
            raise InvalidOrchestrateurError(
                "Le dépôt du tick doit être une chaîne non vide."
            )
        if not isinstance(base_branch, str) or not base_branch.strip():
            raise InvalidOrchestrateurError(
                "La branche de base doit être une chaîne non vide."
            )
        if clock is not None and not callable(clock):
            raise InvalidOrchestrateurError("L'horloge doit être appelable.")
        if authorized_authors is not None and (
            isinstance(authorized_authors, (str, bytes))
            or not isinstance(authorized_authors, Sequence)
            or not all(isinstance(author, str) for author in authorized_authors)
        ):
            raise InvalidOrchestrateurError(
                "Les auteurs autorisés doivent être une séquence de chaînes."
            )
        if adapter is None:
            adapter = NullExecutionAdapter()
        if not callable(getattr(adapter, "execute", None)):
            raise InvalidOrchestrateurError(
                "L'adaptateur doit exposer execute."
            )
        self._repository = repository
        self._forge = forge
        self._adapter = adapter
        self._clock = clock
        self._authorized_authors = authorized_authors
        self._base_branch = base_branch
        self._journal = journal
        self._active: Mission | None = None
        self._loop: OpenLoop | None = None
        self._finished: set[tuple[str, int]] = set()
        self._loaded = False
        self._launch_claim: Callable[..., GuardDecision] | None = None
        self._correction_gate: Callable[[int], GuardDecision | None] | None = None
        self._breaker_gate: Callable[[datetime, int], GuardDecision | None] | None = None
        self._breaker_arm: Callable[[], None] | None = None
        self._closed: dict[int, str] = {}
        self._memory_guard: MemoryGuard | None = None
        self._attempt = 0
        self._process = uuid4().hex
        self._pending_execution: ExecutionResult | None = None
        self._pending_issue: tuple[str, int] | None = None

    def __repr__(self) -> str:
        return f"Orchestrateur(repository={self._repository!r})"

    @property
    def active_mission(self) -> Mission | None:
        return self._active

    def use_launch_guard(self, claim: object) -> None:
        """Branche la trace de relance. Sans appel, la trace reste dans le processus."""
        if not callable(claim):
            raise InvalidOrchestrateurError(
                "Le garde-fou de relance doit être appelable."
            )
        self._launch_claim = claim

    def use_correction_gate(self, gate: Callable[[int], GuardDecision | None]) -> None:
        """Refuse une relance lorsque le plafond de corrections est atteint."""
        if not callable(gate):
            raise InvalidOrchestrateurError(
                "Le plafond de corrections doit être appelable."
            )
        self._correction_gate = gate

    def use_breaker(
        self,
        gate: Callable[[datetime, int], GuardDecision | None],
        arm: Callable[[], None],
    ) -> None:
        """Branche le disjoncteur. Sans appel, aucun refus de ce motif."""
        if not callable(gate) or not callable(arm):
            raise InvalidOrchestrateurError("Le disjoncteur doit être appelable.")
        self._breaker_gate = gate
        self._breaker_arm = arm

    def use_closed_issues(self, issues: Mapping[int, str]) -> None:
        """Empêche de relancer une issue dont la demande est vérifiée ou fusionnée."""
        if not isinstance(issues, Mapping):
            raise InvalidOrchestrateurError(
                "Les issues fermées doivent être une table."
            )
        cleaned: dict[int, str] = {}
        for number, reason in issues.items():
            if type(number) is not int or number <= 0 or reason not in {"verified", "merged"}:
                raise InvalidOrchestrateurError(
                    "Les issues fermées doivent être une table."
                )
            cleaned[number] = reason
        self._closed = cleaned

    def prepare_after_disconnect(self) -> None:
        """Après reconnexion : relit le journal et réutilise le même essai.

        Un résultat d'exécution déjà obtenu (start réussi) est conservé pour
        ne pas rappeler le port au prochain tick.
        """
        if self._attempt > 0:
            self._attempt -= 1
        self._loaded = False
        self._loop = None
        self._active = None

    def tick(self, cycle: CycleReading | None = None) -> TickResult:
        """Consomme un cycle, ou en lit un seul, puis décide sans attendre."""
        self._attempt += 1
        reading = cycle if cycle is not None else self._read_once()
        if not isinstance(reading, CycleReading):
            raise InvalidOrchestrateurError(
                "Le cycle doit provenir de la lecture déjà en place."
            )
        self._require_repository(reading)
        self._ensure_loaded()
        if _blocks_launch(reading):
            return TickResult(
                read_at=reading.read_at,
                outcome=TickOutcome.HALTED,
                active=self._active,
                waiting=(),
                execution=None,
                halt_cause=_halt_cause(reading),
                phase=None if self._loop is None else self._loop.phase,
            )
        eligible = _eligible_missions(reading)
        if self._loop is not None and not self._loop.finished:
            current = _matching(self._loop.mission, eligible)
            if current is None:
                self._active = self._loop.mission
                return TickResult(
                    read_at=reading.read_at,
                    outcome=TickOutcome.HELD,
                    active=self._loop.mission,
                    waiting=eligible,
                    execution=None,
                    phase=self._loop.phase,
                )
            loop, execution = advance(self._loop, current, self._execute)
            self._remember(loop)
            return TickResult(
                read_at=reading.read_at,
                outcome=(
                    TickOutcome.ACTIVATED if execution is not None else TickOutcome.HELD
                ),
                active=current,
                waiting=_others(current, eligible),
                execution=execution,
                phase=loop.phase,
            )
        selectable = tuple(
            mission for mission in eligible if _mission_key(mission) not in self._finished
        )
        chosen = self._selectable_launch(selectable, reading)
        if chosen is None:
            self._active = None
            return TickResult(
                read_at=reading.read_at,
                outcome=TickOutcome.INACTIVE,
                active=None,
                waiting=(),
                execution=None,
            )
        loop = begin(chosen)
        self._remember(loop)
        return TickResult(
            read_at=reading.read_at,
            outcome=TickOutcome.HELD,
            active=chosen,
            waiting=_others(chosen, eligible),
            execution=None,
            phase=loop.phase,
        )

    def _selectable_launch(
        self,
        selectable: tuple[Mission, ...],
        reading: CycleReading,
    ) -> Mission | None:
        for mission in selectable:
            if mission.issue.number in self._closed:
                continue
            decision = self._claim(mission, reading)
            if decision.outcome == "stopped":
                return None
            if decision.outcome == "launched":
                return mission
        return None

    def _claim(self, mission: Mission, reading: CycleReading) -> GuardDecision:
        number = mission.issue.number
        stopped = self._breaker_stop(number, reading.read_at)
        if stopped is not None:
            return stopped
        blocked = self._blocked(number)
        if blocked is not None:
            return blocked
        decision = self._guard_claim(mission, reading)
        if decision.outcome == "launched":
            self._arm_breaker()
        return decision

    def _breaker_stop(self, number: int, now: datetime) -> GuardDecision | None:
        gate = self._breaker_gate
        if gate is None:
            return None
        found = gate(now, number)
        if found is None:
            return None
        if (
            not isinstance(found, GuardDecision)
            or found.issue_number != number
            or found.reason != "disjoncteur"
            or found.outcome != "stopped"
        ):
            raise InvalidOrchestrateurError("Le disjoncteur est illisible.")
        return found

    def _arm_breaker(self) -> None:
        arm = self._breaker_arm
        if arm is not None:
            arm()

    def _guard_claim(self, mission: Mission, reading: CycleReading) -> GuardDecision:
        claim = self._launch_claim
        if claim is None:
            if self._memory_guard is None:
                self._memory_guard = MemoryGuard()
            claim = self._memory_guard.claim
        return claim(
            repository=mission.issue.repository,
            issue_number=mission.issue.number,
            view=_issue_view(mission, reading),
            now=reading.read_at,
            attempt=f"{self._process}:{self._attempt}:{mission.issue.number}",
        )

    def _blocked(self, number: int) -> GuardDecision | None:
        gate = self._correction_gate
        if gate is None:
            return None
        found = gate(number)
        if found is None:
            return None
        if not isinstance(found, GuardDecision) or found.issue_number != number:
            raise InvalidOrchestrateurError("Le plafond de corrections est illisible.")
        if found.reason != "plafond_corrections":
            raise InvalidOrchestrateurError("Le plafond de corrections est illisible.")
        return found

    def _read_once(self) -> CycleReading:
        if self._forge is None:
            raise InvalidOrchestrateurError(
                "Lire un cycle exige la forge injectée, ou un cycle déjà produit."
            )
        if self._authorized_authors is None:
            return read_once(
                self._forge,  # type: ignore[arg-type]
                repository=self._repository,
                clock=self._clock,
            )
        return read_once(
            self._forge,  # type: ignore[arg-type]
            repository=self._repository,
            clock=self._clock,
            authorized_authors=self._authorized_authors,
        )

    def _ensure_loaded(self) -> None:
        if self._loaded:
            return
        self._loaded = True
        if self._journal is None:
            return
        loader = getattr(self._journal, "load_open_loop", None)
        if not callable(loader):
            raise InvalidOrchestrateurError(
                "Le journal de boucle doit relire l'état."
            )
        raw = loader()
        if raw is None:
            return
        if not isinstance(raw, Mapping):
            raise InvalidOrchestrateurError("L'état enregistré est invalide.")
        self._loop = loop_from_saved(raw)
        self._active = self._loop.mission

    def _remember(self, loop: OpenLoop) -> None:
        self._save(loop)
        self._pending_execution = None
        self._pending_issue = None
        if loop.finished:
            self._finished.add(_mission_key(loop.mission))
            self._loop = None
            self._active = None
            return
        self._loop = loop
        self._active = loop.mission

    def _save(self, loop: OpenLoop) -> None:
        if self._journal is None:
            return
        saver = getattr(self._journal, "save_open_loop", None)
        if not callable(saver):
            raise InvalidOrchestrateurError(
                "Le journal de boucle doit enregistrer l'état."
            )
        saver(loop_payload(loop))

    def _execute(self, mission: Mission) -> ExecutionResult:
        branch = f"mission/{mission.issue.number}"
        if branch.strip() == self._base_branch.strip():
            raise InvalidOrchestrateurError(
                "La branche d'exécution doit être distincte de la branche de base."
            )
        request = ExecutionRequest(
            mission=mission,
            branch=branch,
            base_branch=self._base_branch,
        )
        key = _mission_key(mission)
        try:
            if self._pending_execution is not None and self._pending_issue == key:
                result = self._reuse_pending(request, self._pending_execution)
            elif self._loop is not None and self._loop.runtime_id and self._loop.execution is None:
                result = self._query_open_task(request, self._loop.runtime_id)
            else:
                result = self._adapter.execute(request)  # type: ignore[attr-defined]
        except InvalidOrchestrateurError:
            raise
        except HarnessRefusedError:
            return ExecutionResult(
                issue=mission.issue,
                status=ExecutionStatus.FAILED,
                executed=False,
                summary="Le harnais a refusé l'exécution.",
            )
        except Exception as exc:
            raise InvalidOrchestrateurError(
                "L'adaptateur n'a pas pu exécuter la mission."
            ) from exc
        if not isinstance(result, ExecutionResult):
            raise InvalidOrchestrateurError(
                "L'adaptateur doit rendre un ExecutionResult."
            )
        if _result_key(result) != key:
            raise InvalidOrchestrateurError(
                "L'adaptateur doit répondre pour la mission demandée."
            )
        self._pending_execution = result
        self._pending_issue = key
        return result

    def _reuse_pending(
        self,
        request: ExecutionRequest,
        pending: ExecutionResult,
    ) -> ExecutionResult:
        """Reprend un start déjà réussi sans rappeler le port."""
        if pending.in_progress and pending.runtime_id:
            querier = getattr(self._adapter, "query_runtime", None)
            if callable(querier):
                return querier(request, pending.runtime_id)
        return pending

    def _query_open_task(self, request: ExecutionRequest, runtime_id: str) -> ExecutionResult:
        querier = getattr(self._adapter, "query_runtime", None)
        if not callable(querier):
            raise InvalidOrchestrateurError("La tâche en cours ne peut pas être relue.")
        return querier(request, runtime_id)

    def _require_repository(self, cycle: CycleReading) -> None:
        for mission in cycle.missions:
            if mission.issue.repository != self._repository:
                raise InvalidOrchestrateurError(
                    "La mission ne porte pas le dépôt du tick."
                )
        for item in cycle.qualified:
            if item.ref.repository != self._repository:
                raise InvalidOrchestrateurError(
                    "L'issue lue ne porte pas le dépôt du tick."
                )


def _issue_view(mission: Mission, reading: CycleReading) -> IssueView:
    for item in reading.qualified:
        if item.ref == mission.issue:
            return IssueView(
                title=item.title,
                body=item.body,
                state=item.state,
                labels=item.labels,
                updated_at=item.updated_at,
                actors=item.actors,
            )
    return IssueView(
        title=mission.title,
        body=mission.body,
        state="open",
        labels=mission.labels,
    )


def _blocks_launch(cycle: CycleReading) -> bool:
    if cycle.halted or cycle.halt_cause is not None:
        return True
    for item in cycle.qualified:
        if item.decision.halted or STOP_LABEL in item.labels:
            return True
    return any(STOP_LABEL in mission.labels for mission in cycle.missions)


def _halt_cause(cycle: CycleReading) -> HaltCause:
    if cycle.halt_cause is not None:
        return cycle.halt_cause
    return HaltCause.STOP_ISSUE


def _eligible_missions(cycle: CycleReading) -> tuple[Mission, ...]:
    seen: set[tuple[str, int]] = set()
    ordered: list[Mission] = []
    for mission in sorted(cycle.missions, key=lambda item: item.issue.number):
        key = _mission_key(mission)
        if key in seen:
            continue
        seen.add(key)
        ordered.append(mission)
    return tuple(ordered)


def _matching(active: Mission | None, eligible: tuple[Mission, ...]) -> Mission | None:
    if active is None:
        return None
    key = _mission_key(active)
    for mission in eligible:
        if _mission_key(mission) == key:
            return mission
    return None


def _others(active: Mission, eligible: tuple[Mission, ...]) -> tuple[Mission, ...]:
    key = _mission_key(active)
    return tuple(mission for mission in eligible if _mission_key(mission) != key)


def _mission_key(mission: Mission) -> tuple[str, int]:
    return (mission.issue.repository, mission.issue.number)


def _result_key(result: ExecutionResult) -> tuple[str, int]:
    return (result.issue.repository, result.issue.number)


def _require_aware_datetime(value: object, *, field_name: str) -> datetime:
    if not isinstance(value, datetime):
        raise InvalidOrchestrateurError(
            f"Le champ {field_name!r} doit être un datetime."
        )
    if value.tzinfo is None or value.tzinfo.utcoffset(value) is None:
        raise InvalidOrchestrateurError(
            f"Le champ {field_name!r} doit être un datetime conscient du fuseau."
        )
    return value
