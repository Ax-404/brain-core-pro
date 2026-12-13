"""Commande de lecture périodique, puis un passage par lecture non arrêtée.

La commande installée reçoit le propriétaire puis le dépôt. Si l'un des
deux manque, elle lit ``BRAIN_GITHUB_OWNER`` et ``BRAIN_GITHUB_REPOSITORY``.
Le jeton vient de l'argument ou de ``GITHUB_TOKEN``. Une configuration
d'application complète suffit aussi : trois variables non vides et une clé
lisible, permissions au plus 0600. S'il manque encore un propriétaire, un
dépôt, ou à la fois le jeton et cette configuration, elle sort sans appel
réseau. En
``staging``, le dépôt doit figurer dans ``BRAIN_ALLOWED_REPOSITORIES``
avant tout appel. En ``prod``, cette liste n'est pas exigée. Si une
forge est injectée, elle est utilisée telle quelle. Sinon, la commande
construit un GitHubForge avec le transport HTTP. La politique est lue dans
la copie du dépôt si le fichier est là, sinon dans le fichier empaqueté.
Si ``BRAIN_CORE_DATABASE_URL`` est définie, la commande ouvre cette
connexion, la passe au passage, puis la ferme. Si elle est absente, la
lecture a lieu et la base n'est pas ouverte. Chaque cycle écrit le journal.
Lorsque la connexion est ouverte, le démarrage appelle ``apply`` avant la
boucle, sans code. Le tick ne le fait pas. Après une ligne ``prod``, ce
démarrage relit ``unchanged``. Sans cette ligne, ``prod`` refuse
``promotion_incomplete`` et indique ``brain-lecture promouvoir``. Cette
sous-commande vérifie les cinq conditions sur le SHA installé, puis écrit.
``revenir`` demande ``staging``. Une transition refusée s'arrête sans
recopier la valeur.
La commande ne ferme pas d'issue.
Sans adaptateur, la commande installée demande le runtime lorsque
``CURSOR_API_KEY`` est présente et non vide. Sans clé, l'adaptateur nul
reste, sans erreur et sans appel. Un appel qui fixe ``use_runtime``
conserve cette valeur. Tant que l'action code est A0, le passage prépare
et s'arrête.
"""

from __future__ import annotations

import logging
import os
import sys
from collections.abc import Callable, Collection, Mapping, Sequence
from typing import Any
from typing import Literal
from typing import Protocol, runtime_checkable
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from importlib import resources
from importlib.resources.abc import Traversable
from pathlib import Path

from brain_core.autonomy import AutonomyLevel, AutonomyPolicy, parse_policy
from brain_core.autonomy.policy import decide_tier
from brain_core.autonomy.fusion_policy import (
    FusionPolicyError,
    FusionPolicyRequest,
    absent_fusion_request,
    evaluate_fusion_policy,
    switch_value,
)
from brain_core.fusion_ci import (
    AutoMergeDecision,
    FusionNote,
    MergeTarget,
    attempt_ci_merge,
)
from brain_core.forge.app_token import installation_configured
from brain_core.forge.github import (
    GITHUB_TOKEN_ENV_VAR,
    GitHubForge,
    GitHubTransport,
    github_http_transport,
)
from brain_core.forge.ports import Forge
from brain_core.harnais import Authorization, HarnessExecutionAdapter
from brain_core.harnais.transport import CursorTransport
from brain_core.cycle_journal import write_cycle, write_events
from brain_core.corrections import CorrectionRequest, CorrectionSignal
from brain_core.depot import note_repository_refusal, repository_refusal
from brain_core.disjoncteur import Disjoncteur
from brain_core.environnement import (
    CODES,
    ENV_VAR,
    PROD,
    STAGING,
    ProjectDecision,
    ProjectEnvError,
    apply,
    environment_from_env,
)
from brain_core.installe import installed_sha, resolve_reference_sha
from brain_core.promotion_gates import ORDER, first_missing, verify
from brain_core.garde import (
    ClosedGuard,
    GuardConfigError,
    GuardNote,
    config_from_env,
    log_config_error,
    log_no_database,
    log_start,
)
from brain_core.lecture import (
    DEFAULT_READ_INTERVAL,
    CycleReading,
    HaltCause,
    InvalidLectureError,
    read_once,
    sleep_for,
)
from brain_core.orchestrateur import Orchestrateur, TickResult
from brain_core.forge.poll import github_poll, gitea_poll
from brain_core.persistence.poll_store import PostgresPollStore
from brain_core.sondage import PollConfigError, PollSource, PollStore, decision_rows, poll_once
from brain_core.sondage import config_from_env as poll_config_from_env
from brain_core.sondage import stored_closures
from brain_core.statut import StatusDecision, closure_of, publish, publish_main, sha_ok
from brain_core.persistence import (
    DATABASE_URL_ENV,
    ConfigurationError,
    ConnectionProtocol,
    DatabaseConfig,
    ExecutionRunRecord,
    PostgresRepository,
    SwappableConnection,
    is_connection_error,
    open_connection,
    recover,
)
from brain_core.persistence.correction_store import PostgresCorrectionStore
from brain_core.persistence.launch_guard import PostgresLaunchGuard
from brain_core.persistence.project_store import PostgresProjectStore
from brain_core.persistence.reconnexion import RECONNECT_MAX_FAILURES


_POLICY_NAME = "politique-autonomie.yml"
_REPO_POLICY = Path(__file__).resolve().parents[2] / "docs" / _POLICY_NAME
_FORGE_KEY = "github"
_PREPARED_SUMMARY = "Préparé sans exécution : l'action code est A0."
_CURSOR_KEY = "CURSOR_API_KEY"
_OWNER_ENV = "BRAIN_GITHUB_OWNER"
_REPOSITORY_ENV = "BRAIN_GITHUB_REPOSITORY"
_LOG_LEVEL_ENV = "BRAIN_LOG_LEVEL"
_LOG_HANDLER = "brain-lecture"
_LOG_LEVELS = {
    "CRITICAL": logging.CRITICAL,
    "ERROR": logging.ERROR,
    "WARNING": logging.WARNING,
    "INFO": logging.INFO,
    "DEBUG": logging.DEBUG,
}
_CONNECTION_MESSAGE = "Connexion à la base impossible."
_PROMOTE_WORD = "promouvoir"
_REVERT_WORD = "revenir"
_PROMOTE_COMMAND = "brain-lecture promouvoir"
_REVERT_COMMAND = "brain-lecture revenir"
_SUMMARY_DEFAULT = object()
_LOG = logging.getLogger("brain_core.commande")


@dataclass(frozen=True)
class LectureCommandResult:
    """Lectures jusqu'à l'arrêt, ou une préparation sans exécution."""

    interval: timedelta
    halted: bool
    halt_cause: HaltCause | None
    cycles: tuple[CycleReading, ...]
    ticks: tuple[TickResult, ...]
    prepared: bool = False
    launched: bool = False
    recorded: ExecutionRunRecord | None = None
    merges: Literal[False] = False
    automation_reasons: tuple[str, ...] = ()
    merge_permitted: bool = False
    deploy_permitted: bool = False

    def __post_init__(self) -> None:
        if self.merges is not False:
            raise InvalidLectureError("La commande ne fusionne pas.")
        if type(self.merge_permitted) is not bool or type(self.deploy_permitted) is not bool:
            raise InvalidLectureError("La commande ne fusionne pas.")
        if not isinstance(self.automation_reasons, tuple):
            raise InvalidLectureError("Les motifs de fusion sont illisibles.")
        if not isinstance(self.interval, timedelta) or self.interval <= timedelta(0):
            raise InvalidLectureError(
                "L'intervalle de lecture doit être un timedelta strictement positif."
            )
        if not isinstance(self.cycles, tuple) or not self.cycles:
            raise InvalidLectureError(
                "La commande rend au moins une lecture."
            )
        if not all(isinstance(cycle, CycleReading) for cycle in self.cycles):
            raise InvalidLectureError(
                "La commande rend des lectures déjà produites."
            )
        if not isinstance(self.ticks, tuple) or not all(
            isinstance(tick, TickResult) for tick in self.ticks
        ):
            raise InvalidLectureError("Chaque passage rendu est un résultat de tick.")
        if self.recorded is not None and not isinstance(self.recorded, ExecutionRunRecord):
            raise InvalidLectureError(
                "L'enregistrement doit être un résultat du dépôt, ou absent."
            )
        if self.prepared:
            if self.halted or self.halt_cause is not None or self.launched or self.ticks:
                raise InvalidLectureError(
                    "Une préparation en A0 n'appelle pas l'adaptateur."
                )
            if len(self.cycles) != 1 or self.cycles[0].halted:
                raise InvalidLectureError(
                    "Une préparation en A0 suit une lecture qui n'est pas un arrêt."
                )
            return
        if any(cycle.halted for cycle in self.cycles[:-1]) or not self.cycles[-1].halted:
            raise InvalidLectureError("Une lecture arrêtée ne continue pas.")
        if len(self.ticks) != len(self.cycles) - 1:
            raise InvalidLectureError(
                "Un tick suit chaque lecture qui n'est pas un arrêt."
            )
        if not self.halted or self.halt_cause is not self.cycles[-1].halt_cause:
            raise InvalidLectureError(
                "L'arrêt de la commande est celui de la dernière lecture."
            )


def _observe_humans(ledger: PostgresCorrectionStore, cycle: CycleReading) -> None:
    """Un commentaire humain postérieur remet le compteur à zéro."""
    for item in cycle.qualified:
        signals = tuple(CorrectionSignal("comment", login, moment) for login, moment in item.actors)
        if signals:
            ledger.observe("issue", item.ref.number, signals)


def _note_test_failures(
    ledger: PostgresCorrectionStore,
    statuses: tuple[StatusDecision, ...],
    now: datetime,
) -> None:
    """Un échec de tests compte une tentative, une fois par SHA."""
    for item in statuses:
        if item.decision != "echec" or item.reason != "failure" or not sha_ok(item.sha):
            continue
        if item.issue is not None:
            ledger.note(
                CorrectionRequest("issue", item.issue, "tests", f"tests:{item.sha}:{item.issue}", now)
            )
            continue
        if item.pull > 0:
            ledger.note(
                CorrectionRequest("pull", item.pull, "tests", f"tests:{item.sha}:{item.pull}", now)
            )


def _with_ceiling(
    guard: object,
    ledger: PostgresCorrectionStore | None,
) -> tuple[GuardNote, ...]:
    take = getattr(guard, "take_notes", None)
    raw = take() if callable(take) else ()
    base = raw if isinstance(raw, tuple) else ()
    if ledger is None:
        return base
    return base + ledger.take_notes()


def _launch_guard(
    connection: ConnectionProtocol | None,
    environ: Mapping[str, str] | None,
) -> PostgresLaunchGuard | ClosedGuard:
    """Construit le garde-fou. Une valeur illisible arrête avant tout lancement."""
    if environ is None:
        environ = os.environ
    try:
        config = config_from_env(environ)
    except GuardConfigError:
        log_config_error()
        raise InvalidLectureError("Le garde-fou de relance est illisible.") from None
    log_start(config)
    if connection is None:
        log_no_database()
        return ClosedGuard()
    return PostgresLaunchGuard(connection, config)


def _trigger_ci_merge(
    forge: Forge,
    repository: str,
    switch: str | None,
    policy: AutonomyPolicy,
    clock: Callable[[], datetime] | None,
) -> AutoMergeDecision | None:
    """Déclenche l'essai si la forge factice est là et que merge est A2."""
    if policy.level_for("merge") is not AutonomyLevel.A2:
        return None
    if not isinstance(forge, FusionNote):
        return None
    moment = None if clock is None else clock()
    case = _observed_case(forge)
    if case is None:
        return attempt_ci_merge(
            forge,
            MergeTarget(repository, 0, ""),
            absent_fusion_request(switch),
            unknown=("unobserved",),
            now=moment,
        )
    return attempt_ci_merge(forge, case[0], case[1], now=moment)


@runtime_checkable
class _CiCase(Protocol):
    """Cas déjà observé fourni par la forge factice."""

    def ci_merge_case(self) -> tuple[MergeTarget, FusionPolicyRequest] | None: ...


def _observed_case(
    forge: FusionNote,
) -> tuple[MergeTarget, FusionPolicyRequest] | None:
    if not isinstance(forge, _CiCase):
        return None
    found = forge.ci_merge_case()
    if not isinstance(found, tuple) or len(found) != 2:
        return None
    target, request = found
    if not isinstance(target, MergeTarget) or not isinstance(request, FusionPolicyRequest):
        return None
    return (target, request)


def _automation_reasons(
    policy: AutonomyPolicy,
    fusion_reasons: tuple[str, ...],
    ci: AutoMergeDecision | None,
) -> tuple[str, ...]:
    if ci is not None and ci.decision == "refuse":
        return ci.reasons
    if ci is not None:
        return ()
    if policy.level_for("merge") is AutonomyLevel.A2:
        return fusion_reasons
    return ()


def run(
    forge: Forge,
    *,
    repository: str,
    interval: timedelta | None = None,
    sleep: Callable[[timedelta], None] | None = None,
    clock: Callable[[], datetime] | None = None,
    authorized_authors: Sequence[str] | None = None,
    adapter: object | None = None,
    policy_text: str | None = None,
    connection: ConnectionProtocol | None = None,
    use_runtime: bool = False,
    suivi: str | None = None,
    runtime_opener: Callable[..., Any] | None = None,
    environ: Mapping[str, str] | None = None,
    poll: PollSource | None = None,
    poll_store: PollStore | None = None,
    promotion_codes: Collection[str] = (),
) -> LectureCommandResult:
    """Lit, consulte la politique, puis passe ou s'arrête.

    L'intervalle par défaut est celui de la lecture déjà en place. L'attente
    reçoit exactement cette durée, ou celle qui a été donnée, et seulement
    lorsque l'exécution est lancée. Une lecture arrêtée ne produit pas de
    tick. Tant que l'action code est A0, l'adaptateur n'est pas appelé.
    Sans connexion, aucune base n'est ouverte.
    """
    source = os.environ if environ is None else environ
    if not _project_environment_known(source, repository):
        raise InvalidLectureError("L'environnement du projet est inconnu.")
    if connection is not None:
        _record_project_environment(source, repository, connection, clock, promotion_codes)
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

    if type(use_runtime) is not bool:
        raise InvalidLectureError("La demande de runtime doit être un booléen.")
    policy = parse_policy(
        _default_policy_text() if policy_text is None else policy_text
    )
    tier = decide_tier(policy)
    if tier.merges is not False or tier.deploys is not False:
        raise InvalidLectureError("La commande ne fusionne pas.")
    try:
        switch = switch_value(source)
        fusion = evaluate_fusion_policy(absent_fusion_request(switch))
        ci = _trigger_ci_merge(forge, repository, switch, policy, clock)
    except FusionPolicyError:
        raise InvalidLectureError("L'interrupteur de fusion est illisible.") from None
    if fusion.merges is not False or (ci is not None and ci.merges is not False):
        raise InvalidLectureError("La commande ne fusionne pas.")
    automation_reasons = _automation_reasons(policy, fusion.reasons, ci)
    code_level = policy.level_for("code")
    journal = PostgresRepository(connection) if connection is not None else None
    launch_guard = _launch_guard(connection, environ)
    ledger = None if connection is None else PostgresCorrectionStore(connection, repository)
    orchestrateur = Orchestrateur(
        repository=repository,
        journal=journal,
        adapter=_chosen_adapter(
            adapter,
            repository=repository,
            use_runtime=use_runtime,
            suivi=suivi,
            runtime_opener=runtime_opener,
            environ=environ,
        ),
        clock=clock,
        authorized_authors=authorized_authors,
    )
    orchestrateur.use_launch_guard(launch_guard.claim)
    if ledger is not None:
        orchestrateur.use_correction_gate(ledger.refusal)
    breaker = Disjoncteur(open_for=pause)
    orchestrateur.use_breaker(breaker.gate, breaker.arm)
    cycles: list[CycleReading] = []
    ticks: list[TickResult] = []
    failures = 0
    holder = connection if isinstance(connection, SwappableConnection) else None
    while True:
        cycle: CycleReading | None = None
        tick: TickResult | None = None
        closed: dict[int, str] | None = None
        statuses: tuple[StatusDecision, ...] | None = None
        ticked = False
        written = False
        while True:
            invoked_tick = False
            try:
                if cycle is None:
                    cycle = read_once(
                        forge,
                        repository=repository,
                        clock=clock,
                        authorized_authors=authorized_authors,
                    )
                if cycle.halted:
                    if not written:
                        write_cycle(
                            repository=repository, cycle=cycle, tick=None, notes=(), connection=connection,
                        )
                        written = True
                    cycles.append(cycle)
                    failures = 0
                    break
                if code_level is AutonomyLevel.A0:
                    if not written:
                        write_cycle(
                            repository=repository, cycle=cycle, tick=None, notes=(), connection=connection,
                        )
                        written = True
                    cycles.append(cycle)
                    return LectureCommandResult(
                        interval=pause,
                        halted=False,
                        halt_cause=None,
                        cycles=tuple(cycles),
                        ticks=(),
                        prepared=True,
                        launched=False,
                        recorded=_record_prepared(connection, cycle),
                        merges=fusion.merges,
                        automation_reasons=automation_reasons,
                        merge_permitted=tier.merge_permitted,
                        deploy_permitted=tier.deploy_permitted,
                    )
                if closed is None:
                    closed = _learned(
                        forge,
                        poll,
                        poll_store,
                        repository=repository,
                        clock=clock,
                        environ=environ,
                    )
                    orchestrateur.use_closed_issues(closed)
                if statuses is None:
                    statuses = (*publish(forge), *publish_main(forge))
                if ledger is not None and not ticked:
                    _observe_humans(ledger, cycle)
                    _note_test_failures(ledger, statuses, cycle.read_at)
                if not ticked:
                    invoked_tick = True
                    tick = orchestrateur.tick(cycle)
                    ticked = True
                if not written:
                    if tick is None or closed is None or statuses is None:
                        raise InvalidLectureError("L'itération de lecture est incomplète.")
                    write_cycle(
                        repository=repository,
                        cycle=cycle,
                        tick=tick,
                        notes=_with_ceiling(launch_guard, ledger),
                        closed=closed,
                        statuses=statuses,
                        connection=connection,
                    )
                    written = True
                if tick is None:
                    raise InvalidLectureError("L'itération de lecture est incomplète.")
                cycles.append(cycle)
                ticks.append(tick)
                breaker.observe_result(tick.execution, now=cycle.read_at)
                failures = 0
                break
            except Exception as exc:
                if holder is None or not is_connection_error(exc):
                    raise
                failures += 1
                if failures > RECONNECT_MAX_FAILURES:
                    raise SystemExit(1) from None
                failures = recover(
                    holder=holder,
                    environ=source,
                    failures=failures,
                    sleeper=sleeper,
                )
                if invoked_tick and not ticked:
                    orchestrateur.prepare_after_disconnect()
                continue
        if cycle is not None and cycle.halted:
            break
        _dwell(
            sleeper,
            pause,
            poll,
            environ,
            lambda: _learned(forge, poll, poll_store, repository=repository, clock=clock, environ=environ),
        )

    last = cycles[-1]
    return LectureCommandResult(
        interval=pause,
        halted=last.halted,
        halt_cause=last.halt_cause,
        cycles=tuple(cycles),
        ticks=tuple(ticks),
        prepared=False,
        launched=bool(ticks),
        merges=fusion.merges,
        automation_reasons=automation_reasons,
        merge_permitted=tier.merge_permitted,
        deploy_permitted=tier.deploy_permitted,
    )


def resolve_forge(
    forge: Forge | None = None,
    *,
    owner: str | None = None,
    repository: str | None = None,
    token: str | None = None,
    environ: Mapping[str, str] | None = None,
    transport: GitHubTransport | None = None,
) -> tuple[Forge, str]:
    """Choisit la forge de la commande sans ouvrir le réseau ici.

    Une forge injectée est rendue telle quelle. Sans forge, le propriétaire,
    le dépôt, et un jeton (argument ou ``GITHUB_TOKEN``) ou une configuration
    d'application complète, permettent de construire un GitHubForge. Le
    contrôle lit la clé, il n'ouvre pas le réseau. Le transport par défaut
    est celui de l'API publique ; un essai peut en fournir un autre.
    """
    if forge is not None:
        if not isinstance(repository, str) or not repository.strip():
            raise SystemExit(2)
        return forge, repository
    if (
        not isinstance(owner, str)
        or not owner.strip()
        or not isinstance(repository, str)
        or not repository.strip()
        or not _token_provided(token, environ)
    ):
        raise SystemExit(2)
    chosen = github_http_transport if transport is None else transport
    if not callable(chosen):
        raise TypeError("Le transport GitHub doit être appelable.")
    built = GitHubForge(
        owner=owner,
        repo=repository,
        transport=chosen,
        token=token,
        environ=environ,
    )
    return built, f"{owner.strip()}/{repository.strip()}"


def configure_logging(environ: Mapping[str, str] | None = None) -> None:
    """Journal de cycle sur stderr. Un second appel ne duplique pas le handler."""
    source = os.environ if environ is None else environ
    level = _chosen_log_level(source.get(_LOG_LEVEL_ENV))
    logger = logging.getLogger("brain_core")
    logger.setLevel(level)
    logger.propagate = False
    existing = _lecture_handler(logger)
    if existing is not None:
        existing.setLevel(level)
        return
    handler = logging.StreamHandler(sys.stderr)
    handler.setLevel(level)
    handler.name = _LOG_HANDLER
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s %(message)s"))
    logger.addHandler(handler)


def _chosen_log_level(raw: object) -> int:
    if not isinstance(raw, str):
        return logging.INFO
    return _LOG_LEVELS.get(raw.strip().upper(), logging.INFO)


def _lecture_handler(logger: logging.Logger) -> logging.Handler | None:
    for handler in logger.handlers:
        if handler.name == _LOG_HANDLER:
            return handler
    return None


def console(
    argv: list[str] | None = None,
    *,
    environ: Mapping[str, str] | None = None,
    connection: ConnectionProtocol | None = None,
    clock: Callable[[], datetime] | None = None,
) -> None:
    """Point d'entrée installable. Sans argument, lit la ligne et l'environnement."""
    args = list(sys.argv[1:]) if argv is None else list(argv)
    source = os.environ if environ is None else environ
    if args and args[0] == _PROMOTE_WORD:
        dry_run, sha, owner, repository = _promote_argv(args[1:])
        promote_main(
            owner,
            repository,
            environ=source,
            connection=connection,
            clock=clock,
            dry_run=dry_run,
            sha=sha,
        )
        return
    positional = [item for item in args if isinstance(item, str) and not item.startswith("-")]
    if positional and positional[0] == _REVERT_WORD:
        revert_main(
            positional[1] if len(positional) > 1 else None,
            positional[2] if len(positional) > 2 else None,
            environ=source,
            connection=connection,
            clock=clock,
        )
        return
    owner = positional[0] if positional else None
    repository = positional[1] if len(positional) > 1 else None
    main(owner, repository, environ=source)


def promote_main(
    owner: str | None = None,
    repository: str | None = None,
    *,
    environ: Mapping[str, str] | None = None,
    connection: ConnectionProtocol | None = None,
    clock: Callable[[], datetime] | None = None,
    codes: Collection[str] | None = None,
    dry_run: bool = False,
    sha: str | None = None,
    installed: str | None = None,
    lecture: object | None = None,
    summary: object = _SUMMARY_DEFAULT,
) -> None:
    """Vérifie les cinq conditions, puis écrit la ligne prod."""
    source = os.environ if environ is None else environ
    configure_logging(source)
    if not _prod_requested(source):
        _LOG.warning("La promotion exige %s=prod.", ENV_VAR)
        raise SystemExit(2)
    name = _repository_name(owner, repository, source)
    _LOG.info("event=environnement commande=%s", _PROMOTE_COMMAND)
    if codes is not None:
        if dry_run:
            _LOG.info("event=promouvoir dry_run=1 override=1")
            return
        _write_transition(source, connection, clock, PROD, codes, name)
        return
    reference = resolve_reference_sha(
        requested=sha,
        installed=installed_sha(override=installed),
    )
    if reference == "":
        _LOG.warning("La promotion refuse : sha.")
        raise SystemExit(2)
    owned = connection is None
    opened = _opened_connection(source, connection)
    try:
        try:
            observed = summary if isinstance(summary, Mapping) else None
            _codes, states, gate = verify(
                reference,
                connection=opened,
                environ=source,
                lecture=lecture,
                summary=observed,
            )
        except Exception as exc:
            if not is_connection_error(exc):
                raise
            _LOG.warning(_CONNECTION_MESSAGE)
            raise SystemExit(2) from None
        if gate == "refus":
            _LOG.warning("Lecture forge refusée : droits statuses ou checks insuffisants.")
            raise SystemExit(2)
        if gate:
            _LOG.warning("La promotion refuse : %s.", gate)
            raise SystemExit(2)
        parts = " ".join(f"{name}={1 if states.get(name) else 0}" for name in ORDER)
        _LOG.info("event=promouvoir%s %s", " dry_run=1" if dry_run else "", parts)
        if dry_run:
            if any(not states.get(name) for name in ORDER):
                raise SystemExit(2)
            return
        missing = first_missing(states)
        if missing:
            _LOG.warning("La promotion refuse : %s.", missing)
            raise SystemExit(2)
        _write_transition(source, opened, clock, PROD, CODES, name, close=False)
    finally:
        if owned:
            opened.close()


def revert_main(
    owner: str | None = None,
    repository: str | None = None,
    *,
    environ: Mapping[str, str] | None = None,
    connection: ConnectionProtocol | None = None,
    clock: Callable[[], datetime] | None = None,
) -> None:
    """Demande staging. De prod, la transition enregistrée est rollback."""
    source = os.environ if environ is None else environ
    configure_logging(source)
    name = _repository_name(owner, repository, source)
    _LOG.info("event=environnement commande=%s", _REVERT_COMMAND)
    _write_transition(source, connection, clock, STAGING, (), name)


def main(
    forge: Forge | str | None = None,
    repository_positional: str | None = None,
    *,
    repository: str | None = None,
    owner: str | None = None,
    token: str | None = None,
    environ: Mapping[str, str] | None = None,
    transport: GitHubTransport | None = None,
    interval: timedelta | None = None,
    sleep: Callable[[timedelta], None] | None = None,
    clock: Callable[[], datetime] | None = None,
    authorized_authors: Sequence[str] | None = None,
    adapter: object | None = None,
    policy_text: str | None = None,
    connection: ConnectionProtocol | None = None,
    use_runtime: bool | None = None,
    suivi: str | None = None,
    runtime_opener: Callable[..., Any] | None = None,
    promotion_codes: Collection[str] = (),
) -> None:
    """Point d'entrée installable. Sans propriétaire, dépôt ou jeton, aucun appel."""
    configure_logging(os.environ if environ is None else environ)
    env = os.environ if environ is None else environ
    chosen_owner, chosen_repository, chosen_forge = _command_target(
        forge,
        repository_positional,
        owner=owner,
        repository=repository,
        environ=env,
    )
    if _repository_blocked(env, chosen_owner, chosen_repository):
        raise SystemExit(2)
    chosen, repository_name = resolve_forge(
        chosen_forge,
        owner=chosen_owner,
        repository=chosen_repository,
        token=token,
        environ=environ,
        transport=transport,
    )
    if not _project_environment_known(env, repository_name):
        raise SystemExit(2)
    owned = False
    opened = connection
    try:
        if opened is None:
            raw = _connection_from_env(env)
            if raw is not None:
                opened = SwappableConnection(raw)
                owned = True
        source, store = _installed_poll(
            chosen,
            opened,
            repository_name,
            env,
            owner=chosen_owner or "",
            repo=chosen_repository or "",
        )
        run(
            chosen,
            repository=repository_name,
            interval=interval,
            sleep=sleep,
            clock=clock,
            authorized_authors=authorized_authors,
            adapter=adapter,
            policy_text=policy_text,
            connection=opened,
            use_runtime=_runtime_from_installed_command(use_runtime, env),
            suivi=suivi,
            runtime_opener=runtime_opener,
            environ=environ,
            poll=source,
            poll_store=store,
            promotion_codes=promotion_codes,
        )
    except _EnvironmentStop:
        raise SystemExit(2) from None
    finally:
        if owned and opened is not None:
            opened.close()


def _connection_from_env(environ: Mapping[str, str]) -> ConnectionProtocol | None:
    raw = environ.get(DATABASE_URL_ENV)
    if not isinstance(raw, str) or not raw.strip():
        return None
    try:
        return _open_quietly(DatabaseConfig.from_env(environ))
    except ConfigurationError:
        raise SystemExit(_CONNECTION_MESSAGE) from None


def _open_quietly(config: DatabaseConfig) -> ConnectionProtocol:
    try:
        return open_connection(config)
    except ConfigurationError:
        raise
    except Exception as exc:
        raise ConfigurationError(_CONNECTION_MESSAGE) from exc


def _runtime_from_installed_command(
    use_runtime: bool | None,
    environ: Mapping[str, str],
) -> bool:
    """Choisit le runtime de la commande installée sans ouvrir de connexion."""
    if use_runtime is None:
        raw = environ.get(_CURSOR_KEY, "")
        return isinstance(raw, str) and bool(raw.strip())
    if type(use_runtime) is not bool:
        raise InvalidLectureError("La demande de runtime doit être un booléen.")
    return use_runtime


def _chosen_adapter(
    adapter: object | None,
    *,
    repository: str,
    use_runtime: bool,
    suivi: str | None,
    runtime_opener: Callable[..., Any] | None,
    environ: Mapping[str, str] | None,
) -> object | None:
    if adapter is not None or not use_runtime:
        return adapter
    env = os.environ if environ is None else environ
    raw = env.get(_CURSOR_KEY, "")
    if not isinstance(raw, str) or not raw.strip():
        return None
    transport = CursorTransport(
        repository=repository,
        suivi=suivi,
        opener=runtime_opener,
        environ=env,
    )
    return HarnessExecutionAdapter(
        transport,
        authorization=Authorization(token=raw.strip()),
    )


def _token_provided(token: str | None, environ: Mapping[str, str] | None) -> bool:
    """Jeton fourni, ou application complète. Ce contrôle n'ouvre pas le réseau."""
    if isinstance(token, str) and bool(token.strip()):
        return True
    env = os.environ if environ is None else environ
    value = env.get(GITHUB_TOKEN_ENV_VAR, "")
    if isinstance(value, str) and bool(value.strip()):
        return True
    return installation_configured(env)


def _default_policy_text() -> str:
    return _policy_text(_REPO_POLICY, resources.files("brain_core"))


def _policy_text(repo_file: Path, package: Traversable) -> str:
    if repo_file.is_file():
        return repo_file.read_text(encoding="utf-8")
    return package.joinpath(_POLICY_NAME).read_text(encoding="utf-8")


def _command_target(
    forge: Forge | str | None,
    repository_positional: str | None,
    *,
    owner: str | None,
    repository: str | None,
    environ: Mapping[str, str],
) -> tuple[str | None, str | None, Forge | None]:
    chosen_owner = _nonempty(owner)
    chosen_repository = _nonempty(repository)
    if isinstance(forge, str):
        if chosen_owner is None:
            chosen_owner = _nonempty(forge)
        if chosen_repository is None:
            chosen_repository = _nonempty(repository_positional)
        chosen_forge: Forge | None = None
    else:
        chosen_forge = forge
        if chosen_repository is None:
            chosen_repository = _nonempty(repository_positional)
    if chosen_owner is None or chosen_repository is None:
        cli_owner, cli_repository = _installed_arguments()
        if chosen_owner is None:
            chosen_owner = cli_owner
        if chosen_repository is None:
            chosen_repository = cli_repository
    if chosen_owner is None:
        chosen_owner = _from_environ(environ, _OWNER_ENV)
    if chosen_repository is None:
        chosen_repository = _from_environ(environ, _REPOSITORY_ENV)
    return chosen_owner, chosen_repository, chosen_forge


def _installed_arguments() -> tuple[str | None, str | None]:
    if not sys.argv:
        return None, None
    if Path(sys.argv[0]).name.split(".")[0] != "brain-lecture":
        return None, None
    positional = [item for item in sys.argv[1:] if not item.startswith("-")]
    owner = _nonempty(positional[0]) if positional else None
    repository = _nonempty(positional[1]) if len(positional) > 1 else None
    return owner, repository


def _from_environ(environ: Mapping[str, str], key: str) -> str | None:
    value = environ.get(key)
    if not isinstance(value, str):
        return None
    return _nonempty(value)


def _nonempty(value: str | None) -> str | None:
    if not isinstance(value, str):
        return None
    stripped = value.strip()
    if not stripped:
        return None
    return stripped


def _dwell(
    sleeper: Callable[[timedelta], None], pause: timedelta, poll: PollSource | None,
    environ: Mapping[str, str] | None, again: Callable[[], object],
) -> None:
    if poll is None:
        sleeper(pause)
        return
    try:
        seconds = poll_config_from_env(os.environ if environ is None else environ).interval_seconds
    except PollConfigError:
        raise InvalidLectureError("Le sondage est illisible.") from None
    step = timedelta(seconds=seconds)
    if step >= pause:
        sleeper(pause)
        return
    left = pause
    while left > timedelta(0):
        delay = step if step < left else left
        sleeper(delay)
        left -= delay
        if left > timedelta(0):
            again()


def _learned(
    forge: Forge, poll: PollSource | None, store: PollStore | None, *, repository: str,
    clock: Callable[[], datetime] | None, environ: Mapping[str, str] | None,
) -> dict[int, str]:
    live = closure_of(forge)
    if poll is None:
        return live
    try:
        config = poll_config_from_env(os.environ if environ is None else environ)
    except PollConfigError:
        raise InvalidLectureError("Le sondage est illisible.") from None
    moment = _moment(clock)
    if store is None:
        write_events((("refus", "no_database", "", 0, 0, ""),), repository=repository, read_at=moment)
        return live
    rows = decision_rows(poll_once(poll, store, now=moment, config=config))
    write_events(rows, repository=repository, read_at=moment)
    return _merge_closed(live, stored_closures(store))


def _merge_closed(live: dict[int, str], extra: dict[int, str]) -> dict[int, str]:
    merged = dict(live)
    for number, reason in extra.items():
        if reason == "merged" or number not in merged:
            merged[number] = reason
    return merged


def _repository_blocked(
    environ: Mapping[str, str],
    owner: str | None,
    repository: str | None,
) -> bool:
    """Arrête le staging avant la forge. Prod et cible absente passent."""
    code = repository_refusal(environ, owner, repository)
    if code is None:
        return False
    note_repository_refusal(code)
    return True


class _EnvironmentStop(InvalidLectureError):
    """Arrêt de démarrage. Le message est un motif fixe."""


class _ClosedProjectStore:
    """Aucun accès : une valeur inconnue n'ouvre pas la ligne."""

    def load(self, repository: str) -> None:
        del repository
        raise ProjectEnvError("La ligne d'environnement est illisible.")

    def save(self, line: object) -> None:
        del line
        raise ProjectEnvError("La ligne d'environnement est illisible.")


def _project_environment_known(environ: Mapping[str, str], repository: str) -> bool:
    """Refuse une valeur hors staging|prod avant toute écriture."""
    try:
        environment_from_env(environ)
    except ProjectEnvError:
        raw = environ.get(ENV_VAR, "")
        apply(
            _ClosedProjectStore(),
            repository,
            raw if isinstance(raw, str) else "",
            (),
            datetime.now(timezone.utc),
        )
        return False
    return True


def _prod_requested(environ: Mapping[str, str]) -> bool:
    try:
        return environment_from_env(environ) == PROD
    except ProjectEnvError:
        return False


def _repository_name(owner: str | None, repository: str | None, environ: Mapping[str, str]) -> str:
    chosen_owner = _nonempty(owner) or _from_environ(environ, _OWNER_ENV)
    chosen_repository = _nonempty(repository) or _from_environ(environ, _REPOSITORY_ENV)
    if chosen_owner is None or chosen_repository is None:
        _LOG.warning("event=environnement reason=depot")
        raise SystemExit(2)
    return chosen_owner + "/" + chosen_repository


def _write_transition(
    environ: Mapping[str, str],
    connection: ConnectionProtocol | None,
    clock: Callable[[], datetime] | None,
    requested: str,
    codes: Collection[str],
    repository: str,
    *,
    close: bool = True,
) -> None:
    owned = connection is None and close
    opened = _opened_connection(environ, connection)
    try:
        try:
            decision = apply(
                PostgresProjectStore(opened), repository, requested, codes, _moment(clock),
            )
        except ProjectEnvError:
            _LOG.warning("event=environnement reason=illisible")
            raise SystemExit(2) from None
        except Exception as exc:
            if not is_connection_error(exc):
                raise
            _LOG.warning(_CONNECTION_MESSAGE)
            raise SystemExit(2) from None
        _announce(decision)
    finally:
        if owned:
            opened.close()


def _promote_argv(
    args: list[str],
) -> tuple[bool, str | None, str | None, str | None]:
    dry_run = False
    sha: str | None = None
    positional: list[str] = []
    index = 0
    while index < len(args):
        item = args[index]
        if item == "--dry-run":
            dry_run = True
            index += 1
            continue
        if item == "--sha":
            if index + 1 >= len(args) or not sha_ok(args[index + 1]):
                _LOG.warning("La promotion refuse : sha.")
                raise SystemExit(2)
            sha = args[index + 1]
            index += 2
            continue
        if item.startswith("-"):
            _LOG.warning("La promotion refuse : usage.")
            raise SystemExit(2)
        positional.append(item)
        index += 1
    owner = positional[0] if positional else None
    repository = positional[1] if len(positional) > 1 else None
    return dry_run, sha, owner, repository


def _opened_connection(
    environ: Mapping[str, str], connection: ConnectionProtocol | None,
) -> ConnectionProtocol:
    if connection is not None:
        return connection
    try:
        opened = _connection_from_env(environ)
    except SystemExit:
        _LOG.warning(_CONNECTION_MESSAGE)
        raise SystemExit(2) from None
    if opened is None:
        _LOG.warning(_CONNECTION_MESSAGE)
        raise SystemExit(2)
    return opened


def _announce(decision: ProjectDecision) -> None:
    if decision.decision == "refused":
        _LOG.warning("La transition d'environnement est refusée : %s.", decision.reason)
        raise SystemExit(2)
    _LOG.info(
        "event=environnement decision=%s reason=%s environment=%s",
        decision.decision,
        decision.reason,
        decision.environment,
    )


def _record_project_environment(
    environ: Mapping[str, str],
    repository: str,
    connection: ConnectionProtocol,
    clock: Callable[[], datetime] | None,
    codes: Collection[str],
) -> None:
    """Écrit la ligne au démarrage, ou s'arrête si la transition est refusée.

    Le tick ne le fait pas. La variable dure le temps du processus : au
    redémarrage, le même environnement ne produit pas une seconde ligne.
    Les codes sont ceux déjà fournis. Ce passage ne les redécouvre pas.
    La commande de lecture n'en fournit aucun. Le refus ``promotion_incomplete``
    indique ``brain-lecture promouvoir``.
    """
    try:
        requested = environment_from_env(environ)
        decision = apply(
            PostgresProjectStore(connection),
            repository,
            requested,
            codes,
            _moment(clock),
        )
    except ProjectEnvError as exc:
        raise _EnvironmentStop(str(exc)) from None
    except Exception as exc:
        if not is_connection_error(exc):
            raise
        _LOG.warning(_CONNECTION_MESSAGE)
        raise SystemExit(2) from None
    if decision.decision == "refused":
        if decision.reason == "promotion_incomplete":
            _LOG.warning(
                "La transition d'environnement est refusée : promotion_incomplete. Lancez : %s",
                _PROMOTE_COMMAND,
            )
            raise _EnvironmentStop(
                "La transition d'environnement est refusée : promotion_incomplete. Lancez : "
                + _PROMOTE_COMMAND
                + "."
            )
        raise _EnvironmentStop("La transition d'environnement est refusée : " + decision.reason + ".")


def _moment(clock: Callable[[], datetime] | None) -> datetime:
    moment = datetime.now(timezone.utc) if clock is None else clock()
    if moment.tzinfo is None:
        return moment.replace(tzinfo=timezone.utc)
    return moment


def _installed_poll(
    forge: Forge, connection: ConnectionProtocol | None, repository: str,
    environ: Mapping[str, str], *, owner: str, repo: str,
) -> tuple[PollSource | None, PollStore | None]:
    gitea = environ.get("FORGE_ACTIVE", "").strip() == "gitea"
    source: PollSource | None
    if gitea:
        source = gitea_poll(environ, owner=owner, repo=repo)
    elif isinstance(forge, GitHubForge):
        source = github_poll(forge)
    else:
        source = None
    if source is None or connection is None:
        return source, None
    return source, PostgresPollStore(connection, repository, "gitea" if gitea else "github")


def _record_prepared(
    connection: ConnectionProtocol | None,
    cycle: CycleReading,
) -> ExecutionRunRecord | None:
    if connection is None:
        return None
    subject = cycle.missions[0] if cycle.missions else None
    if subject is None:
        if not cycle.qualified:
            return None
        item = cycle.qualified[0]
        number = item.ref.number
        title = item.title
        body = item.body
        author = item.author
        labels = item.labels
        repository = item.ref.repository
    else:
        number = subject.issue.number
        title = subject.title
        body = subject.body
        author = subject.author
        labels = subject.labels
        repository = subject.issue.repository
    store = PostgresRepository(connection)
    tracked = store.upsert_issue(
        forge=_FORGE_KEY,
        repository=repository,
        issue_number=number,
        title=title,
        body=body,
        author=author,
        state="open",
        labels=labels,
    )
    return store.record_execution_run(
        issue_id=tracked.id,
        adapter_name="passage",
        branch=f"mission/{number}",
        base_branch="main",
        status="skipped",
        executed=False,
        summary=_PREPARED_SUMMARY,
    )
