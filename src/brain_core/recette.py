"""Commande ``recette`` : un scénario sur le dépôt de test, un verdict.

Sans ``--lancer``, aucun lancement n'est appelé. La passe lit
``BRAIN_RECETTE_REPOSITORY`` et ``BRAIN_RECETTE_TOKEN``. Ce dépôt ne
nomme pas le vrai dépôt. Le verdict porte ``BRAIN_RECETTE_SHA``.
``recette-publier`` pose ``brain-pro-ci/recette`` à part, avec les
identifiants qui posent déjà les statuts.
"""

from __future__ import annotations

import json
import logging
import os
import re
import sys
from collections.abc import Callable, Mapping
from contextvars import ContextVar
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from brain_core.corrections import CorrectionRequest
from brain_core.depot import ALLOWED_REPOSITORIES_ENV
from brain_core.environnement import ENV_VAR, PROD
from brain_core.forge.app_token import (
    GITHUB_APP_ID_ENV,
    GITHUB_APP_INSTALLATION_ID_ENV,
    GITHUB_APP_PRIVATE_KEY_PATH_ENV,
)
from brain_core.forge.github import GITHUB_TOKEN_ENV_VAR, GitHubForge, github_http_transport
from brain_core.forge.ports import ForgeError
from brain_core.persistence import (
    DATABASE_URL_ENV,
    ConfigurationError,
    ConnectionProtocol,
    DatabaseConfig,
    open_connection,
)
from brain_core.persistence.correction_store import PostgresCorrectionStore
from brain_core.statut import sha_ok


_LOG = logging.getLogger("brain_core.recette")
_OWNER = "BRAIN_GITHUB_OWNER"
_REPO = "BRAIN_GITHUB_REPOSITORY"
_RECETTE = "BRAIN_RECETTE_REPOSITORY"
_TOKEN = "BRAIN_RECETTE_TOKEN"  # nosec B105 # nom de variable
_SHA_ENV = "BRAIN_RECETTE_SHA"
_VERDICT = "recette-verdict.json"
_STATUS_KEYS = (
    GITHUB_TOKEN_ENV_VAR,
    GITHUB_APP_ID_ENV,
    GITHUB_APP_INSTALLATION_ID_ENV,
    GITHUB_APP_PRIVATE_KEY_PATH_ENV,
)
_ATTEMPTS = 3
_CODE = re.compile(r"^[a-z][a-z0-9_-]{0,31}$")
_LABEL = re.compile(r"^[a-z0-9][a-z0-9/_-]{0,40}$")
_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,80}/[A-Za-z0-9][A-Za-z0-9._-]{0,80}$")
_NOM = re.compile(r"^[a-z][a-z0-9-]{0,40}$")
_CASES = ("refus", "plafonds", "issue-illisible")
_UNREADABLE_LABEL = "illisible"
_BRIEF_TITLES = ("### OBJECTIF", "### FINI QUAND", "### JAMAIS")
_BRIEF_FOLDED = frozenset(title.casefold() for title in _BRIEF_TITLES)
_WARN = frozenset({"indetermine", "verrou", "sans_base"})
_LEDGER: ContextVar[object | None] = ContextVar("recette_ledger", default=None)
_STATUS_LOG = frozenset(
    {
        "statut_success",
        "statut_failure",
        "statut_error",
        "statut_idempotent",
        "statut_permission",
        "statut_retry",
        "statut_illisible",
        "statut_avance",
        "statut_refus",
        "statut_ecart",
        "statut_depot",
        "statut_melange",
    }
)
_STATUS_WARN = frozenset(
    {
        "statut_permission",
        "statut_retry",
        "statut_illisible",
        "statut_avance",
        "statut_refus",
        "statut_ecart",
        "statut_depot",
        "statut_melange",
    }
)
_POSTED = {"success": "statut_success", "failure": "statut_failure", "error": "statut_error"}
_READ_STATES = frozenset({"success", "failure", "error", "pending", "absent", "permission", "unavailable"})
_PUT_RESULTS = frozenset({"ok", "permission", "unavailable"})
IssueSnap = tuple[tuple[int, str, tuple[str, ...]], ...]
PullSnap = tuple[tuple[int, str, str], ...]


class RecetteUnavailable(Exception):
    """Lecture instable ou délai dépassé. Le message ne porte pas de secret."""


class RecetteUnreadable(Exception):
    """Issue illisible. Le message de la forge n'est pas repris."""


@dataclass(frozen=True)
class Request:
    scenario: str
    cycles: int
    verdict: str | None
    launch: bool


@dataclass(frozen=True)
class _Bound:
    client: object
    executor: object | None
    path: Path
    accepted: bool
    env: Mapping[str, str]


@dataclass(frozen=True)
class Scenario:
    nom: str
    issues: IssueSnap
    pulls: PullSnap
    decisions: tuple[str, ...] | None
    statuts: tuple[str, ...] | None
    journal: tuple[str, ...] | None
    cases: tuple[tuple[str, str], ...]


@dataclass(frozen=True)
class Seen:
    decisions: frozenset[str]
    statuts: frozenset[str]
    journal: frozenset[str]
    unreadable: bool
    launched: bool


@dataclass(frozen=True)
class _Pass:
    seen: Seen | None
    moved: bool


def main(
    argv: list[str] | None = None,
    *,
    environ: Mapping[str, str] | None = None,
    client: object | None = None,
    executor: object | None = None,
    cwd: Path | None = None,
    client_factory: Callable[[Mapping[str, str]], object] | None = None,
) -> int:
    """Exécute la recette et rend 0, 1 ou 2."""
    env = {} if environ is None else environ
    root = Path.cwd() if cwd is None else cwd
    request = _parse([] if argv is None else argv)
    if request is None:
        _write(root / _VERDICT, "", "", ["scenario"])
        return 1
    path, accepted = _verdict_path(request.verdict, root)
    scenario = _load(root / request.scenario)
    if scenario is None:
        _write(path, "", "", ["scenario"])
        return 1
    owner, repo = _recette_target(env)
    if not _lock(env, owner, repo):
        _warn("verrou")
        ecarts = ["verrou"]
        if not accepted:
            ecarts = ["chemin_verdict", *ecarts]
        _write(path, "", scenario.nom, ecarts)
        return 1
    forge = client if client is not None else _open_client(env, client_factory)
    active, opened = _ledger(env, f"{owner}/{repo}")
    token = _LEDGER.set(active) if active is not None else None
    try:
        return _run(request, scenario, _Bound(forge, executor, path, accepted, env))
    finally:
        if token is not None:
            _LEDGER.reset(token)
        if opened is not None:
            opened.close()


def console(argv: list[str] | None = None, *, environ: Mapping[str, str] | None = None) -> None:
    """Point d'entrée installable. Sans argument, lit la ligne et l'environnement."""
    args = list(sys.argv[1:]) if argv is None else list(argv)
    source = os.environ if environ is None else environ
    raise SystemExit(main(args, environ=source))


def publier(argv: list[str] | None = None, *, environ: Mapping[str, str] | None = None) -> None:
    """Publication installable. Sans argument, lit la ligne et l'environnement."""
    args = list(sys.argv[1:]) if argv is None else list(argv)
    source = os.environ if environ is None else environ
    raise SystemExit(publish(args, environ=source))


def publish(
    argv: list[str] | None = None,
    *,
    environ: Mapping[str, str] | None = None,
    client: object | None = None,
    cwd: Path | None = None,
    client_factory: Callable[[Mapping[str, str]], object] | None = None,
) -> int:
    """Pose le statut sur le vrai dépôt, ou refuse sans appel utile."""
    env = {} if environ is None else environ
    root = Path.cwd() if cwd is None else cwd
    path = _publish_path(argv, root)
    if path is None:
        _journal("statut_illisible")
        return 1
    blocked = _publish_block(env)
    if blocked is not None:
        _journal(blocked)
        return 1
    parsed = _strict_verdict(path)
    if parsed is None:
        _journal("statut_illisible")
        return 1
    sha, ecarts = parsed
    if ecarts:
        _journal("statut_ecart")
        return 1
    return _publish_sha(env, sha, client, client_factory)


def _run(request: Request, scenario: Scenario, bound: _Bound) -> int:
    client = bound.client
    watched = _retry(lambda: _text(client, "head"))
    if watched is None or not sha_ok(watched):
        _warn("indetermine")
        return _close(bound, scenario.nom, _code_sha(bound.env))
    passed = _cycles(request, scenario, client, bound.executor, watched)
    if passed.seen is None:
        _warn("indetermine")
        return _close(bound, scenario.nom, _code_sha(bound.env))
    extra = _restore(client, scenario)
    if extra is None:
        _warn("indetermine")
        return _close(bound, scenario.nom, _code_sha(bound.env))
    ecarts = [*_ecarts(scenario, passed.seen), *extra]
    if not bound.accepted:
        ecarts = ["chemin_verdict", *ecarts]
    marked = _code_sha(bound.env)
    if not sha_ok(marked):
        ecarts = ["sha", *ecarts]
    _write(bound.path, marked, scenario.nom, ecarts)
    if ecarts:
        _count_recette(scenario, marked)
    return 1 if ecarts else 0


def _close(bound: _Bound, nom: str, sha: str) -> int:
    ecarts = [*_prefix(bound.accepted), "indetermine"]
    _write(bound.path, sha, nom, ecarts)
    return 2


def _cycles(
    request: Request,
    scenario: Scenario,
    client: object,
    executor: object | None,
    sha: str,
) -> _Pass:
    decisions: set[str] = set()
    statuts: set[str] = set()
    journal: set[str] = set()
    unreadable = False
    for _ in range(request.cycles):
        current = _retry(lambda: _text(client, "head"))
        if current != sha:
            return _Pass(None, isinstance(current, str))
        step = _step(client, scenario, sha, decisions, statuts, journal)
        if step is None:
            return _Pass(None, False)
        unreadable = unreadable or step
    launched = _launch(executor, request.launch)
    seen = Seen(frozenset(decisions), frozenset(statuts), frozenset(journal), unreadable, launched)
    return _Pass(seen, False)


def _step(
    client: object,
    scenario: Scenario,
    sha: str,
    decisions: set[str],
    statuts: set[str],
    journal: set[str],
) -> bool | None:
    found_decisions = _retry(lambda: _texts(client, "decisions"))
    found_statuts = _retry(lambda: _texts(client, "statuses", sha))
    found_journal = _retry(lambda: _texts(client, "journal"))
    if found_decisions is None or found_statuts is None or found_journal is None:
        return None
    decisions.update(found_decisions)
    statuts.update(found_statuts)
    journal.update(found_journal)
    marked = _marked(client)
    if marked is None:
        return None
    unreadable = marked
    for number, _state, _labels in scenario.issues:
        state = _issue_state(client, number)
        if state is None:
            return None
        unreadable = unreadable or state == "illisible"
    return unreadable


def _marked(client: object) -> bool | None:
    """Vrai si une issue étiquetée n'est pas un brief. None si la forge échoue."""
    method = getattr(client, "marked", None)
    if not callable(method):
        return False
    try:
        value = method()
    except RecetteUnreadable:
        return True
    except RecetteUnavailable:
        return None
    except ForgeError:
        return None
    if isinstance(value, bool):
        return value
    return None


def _brief_gap(labels: object, body: object) -> bool:
    """Vrai pour l'étiquette exacte et un corps qui n'est pas un brief."""
    if not isinstance(labels, tuple) or _UNREADABLE_LABEL not in labels:
        return False
    if not isinstance(body, str):
        return False
    return not _valid_brief(body)


def _valid_brief(body: str) -> bool:
    """Trois titres exacts, dans l'ordre, chacun suivi d'un texte non vide."""
    found: list[tuple[int, str]] = []
    lines = body.splitlines()
    for index, line in enumerate(lines):
        if line in _BRIEF_TITLES:
            found.append((index, line))
            continue
        if line.strip().casefold() in _BRIEF_FOLDED:
            return False
    if tuple(kind for _index, kind in found) != _BRIEF_TITLES:
        return False
    for position, (index, _title) in enumerate(found):
        end = found[position + 1][0] if position + 1 < len(found) else len(lines)
        if "\n".join(lines[index + 1 : end]).strip() == "":
            return False
    return True


def _issue_state(client: object, number: int) -> str | None:
    waits = 0
    while waits < _ATTEMPTS:
        try:
            _call(client, "issue", number)
        except RecetteUnreadable:
            return "illisible"
        except RecetteUnavailable:
            waits += 1
        except ForgeError:
            waits += 1
        else:
            return "lisible"
    return None


def _launch(executor: object | None, enabled: bool) -> bool:
    if not enabled:
        return False
    method = getattr(executor, "launch", None)
    if callable(method):
        method()
    return True


def _confirmed(call: Callable[[], object]) -> bool:
    """Trois essais. Seul ``ok`` confirme la remise."""
    for _attempt in range(_ATTEMPTS):
        try:
            result = call()
        except RecetteUnavailable:
            continue
        except ForgeError:
            continue
        if result == "ok":
            return True
    return False


def _restore(client: object, scenario: Scenario) -> list[str] | None:
    """Écarts de remise, ou None si la relecture ne confirme pas l'état."""
    try:
        result = _call(client, "restore", scenario.issues, scenario.pulls)
    except RecetteUnavailable:
        return None
    except ForgeError:
        return None
    if result == "tete":
        return ["tete"]
    return []


def _ecarts(scenario: Scenario, seen: Seen) -> list[str]:
    observed = {
        "refus": _refus_code(seen.decisions),
        "plafonds": "plafond" if not seen.launched else "lancement",
        "issue-illisible": "illisible" if seen.unreadable else "lisible",
    }
    found = [case_id for case_id, expected in scenario.cases if observed.get(case_id) != expected]
    if scenario.decisions is not None and seen.decisions != frozenset(scenario.decisions):
        found.append("decision")
    if scenario.statuts is not None and seen.statuts != frozenset(scenario.statuts):
        found.append("statut")
    if scenario.journal is not None and seen.journal != frozenset(scenario.journal):
        found.append("journal")
    return found


def _refus_code(decisions: frozenset[str]) -> str:
    if "refus" in decisions:
        return "refus"
    if "accepte" in decisions:
        return "accepte"
    return "absent"


def _parse(argv: list[str]) -> Request | None:
    scenario = ""
    cycles = ""
    verdict: str | None = None
    launch = False
    index = 0
    while index < len(argv):
        item = argv[index]
        if item == "--lancer":
            launch = True
            index += 1
            continue
        if item not in {"--scenario", "--cycles", "--verdict"} or index + 1 >= len(argv):
            return None
        value = argv[index + 1]
        if value.startswith("-"):
            return None
        if item == "--scenario":
            scenario = value
        elif item == "--cycles":
            cycles = value
        else:
            verdict = value
        index += 2
    if scenario == "" or not cycles.isdecimal() or int(cycles) < 1:
        return None
    return Request(scenario, int(cycles), verdict, launch)


def _verdict_path(raw: str | None, root: Path) -> tuple[Path, bool]:
    default = root / _VERDICT
    if raw is None:
        return default, True
    candidate = Path(raw)
    if candidate.is_absolute():
        return default, False
    resolved = (root / candidate).resolve()
    base = root.resolve()
    if resolved != base and base not in resolved.parents:
        return default, False
    return resolved, True


def _load(path: Path) -> Scenario | None:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    if not isinstance(payload, dict) or not _version_ok(payload.get("version"), "version" in payload):
        return None
    nom = payload.get("nom")
    if not isinstance(nom, str) or _NOM.fullmatch(nom) is None:
        return None
    cases = _cases(payload.get("cas"))
    depart = _depart(payload.get("depart"), "depart" in payload)
    attentes = _attentes(payload.get("attentes"), "attentes" in payload)
    if cases is None or depart is None or attentes is None:
        return None
    issues, pulls = depart
    decisions, statuts, journal = attentes
    return Scenario(nom, issues, pulls, decisions, statuts, journal, cases)


def _version_ok(value: object, present: bool) -> bool:
    if not present:
        return True
    return value == 1


def _depart(value: object, present: bool) -> tuple[IssueSnap, PullSnap] | None:
    if not present:
        return (), ()
    if not isinstance(value, dict):
        return None
    issues = _issues(value.get("issues"))
    pulls = _pulls(value.get("pulls"))
    if issues is None or pulls is None:
        return None
    return issues, pulls


def _attentes(
    value: object,
    present: bool,
) -> tuple[tuple[str, ...] | None, tuple[str, ...] | None, tuple[str, ...] | None] | None:
    if not present:
        return None, None, None
    if not isinstance(value, dict):
        return None
    decisions = _codes(value.get("decisions"))
    statuts = _codes(value.get("statuts"))
    journal = _codes(value.get("journal"))
    if decisions is None or statuts is None or journal is None:
        return None
    return decisions, statuts, journal


def _issues(value: object) -> IssueSnap | None:
    if not isinstance(value, list):
        return None
    rows: list[tuple[int, str, tuple[str, ...]]] = []
    for item in value:
        if not isinstance(item, dict):
            return None
        number = item.get("number")
        state = item.get("state")
        labels = _labels(item.get("labels"))
        if type(number) is not int or number < 1 or state not in {"open", "closed"} or labels is None:
            return None
        rows.append((number, state, labels))
    return tuple(rows)


def _pulls(value: object) -> PullSnap | None:
    if not isinstance(value, list):
        return None
    rows: list[tuple[int, str, str]] = []
    for item in value:
        if not isinstance(item, dict):
            return None
        number = item.get("number")
        state = item.get("state")
        head = item.get("head")
        if type(number) is not int or number < 1 or state not in {"open", "closed"}:
            return None
        if not isinstance(head, str) or not sha_ok(head):
            return None
        rows.append((number, state, head))
    return tuple(rows)


def _cases(value: object) -> tuple[tuple[str, str], ...] | None:
    if not isinstance(value, list):
        return None
    rows: list[tuple[str, str]] = []
    for item in value:
        if not isinstance(item, dict):
            return None
        case_id = item.get("id")
        expected = item.get("attendu")
        if not isinstance(case_id, str) or not isinstance(expected, str):
            return None
        if case_id not in _CASES or _CODE.fullmatch(expected) is None:
            return None
        rows.append((case_id, expected))
    found = {case_id for case_id, _expected in rows}
    if found != set(_CASES) or len(rows) != len(_CASES):
        return None
    return tuple(rows)


def _codes(value: object) -> tuple[str, ...] | None:
    if not isinstance(value, list) or not all(isinstance(item, str) and _CODE.fullmatch(item) for item in value):
        return None
    return tuple(value)


def _kept_labels(
    current: tuple[str, ...],
    desired: tuple[str, ...],
    managed: frozenset[str],
) -> tuple[str, ...]:
    foreign = tuple(label for label in current if label not in managed)
    added = tuple(label for label in desired if label not in foreign)
    return foreign + added


def _same_issue(
    row: tuple[int, str, tuple[str, ...]] | None,
    state: str,
    labels: tuple[str, ...],
) -> bool:
    return row is not None and row[1] == state and set(row[2]) == set(labels)


def _labels(value: object) -> tuple[str, ...] | None:
    if not isinstance(value, list) or not all(isinstance(item, str) and _LABEL.fullmatch(item) for item in value):
        return None
    return tuple(value)


def _lock(env: Mapping[str, str], owner: str, repo: str) -> bool:
    """Vrai si la passe peut lire le dépôt de test. Le vrai dépôt reste dehors."""
    if _prod(env):
        return False
    target = f"{owner}/{repo}"
    if _NAME.fullmatch(target) is None or _names_real(env):
        return False
    return _listed(env, target)


def _prod(env: Mapping[str, str]) -> bool:
    raw = env.get(ENV_VAR, "")
    return isinstance(raw, str) and raw.strip().casefold() == PROD


def _listed(env: Mapping[str, str], target: str) -> bool:
    if ALLOWED_REPOSITORIES_ENV not in env:
        return False
    raw = env.get(ALLOWED_REPOSITORIES_ENV)
    if not isinstance(raw, str) or raw.strip() == "":
        return False
    parts = tuple(part.strip() for part in raw.split(","))
    if any(part == "" or _NAME.fullmatch(part) is None for part in parts):
        return False
    return target in parts


def _target(env: Mapping[str, str]) -> tuple[str, str]:
    owner = env.get(_OWNER, "")
    repo = env.get(_REPO, "")
    if not isinstance(owner, str) or not isinstance(repo, str):
        return "", ""
    return owner.strip(), repo.strip()


def _recette_target(env: Mapping[str, str]) -> tuple[str, str]:
    raw = env.get(_RECETTE, "")
    if not isinstance(raw, str):
        return "", ""
    parts = raw.strip().split("/")
    if len(parts) != 2:
        return "", ""
    return parts[0], parts[1]


def _names_real(env: Mapping[str, str]) -> bool:
    named = env.get(_RECETTE, "")
    if not isinstance(named, str):
        return False
    owner, repo = _target(env)
    real = f"{owner}/{repo}"
    if _NAME.fullmatch(real) is None:
        return False
    return named.strip() == real


def _code_sha(env: Mapping[str, str]) -> str:
    raw = env.get(_SHA_ENV, "")
    if isinstance(raw, str) and sha_ok(raw.strip()):
        return raw.strip()
    return ""


def _same_secret(env: Mapping[str, str]) -> bool:
    recipe = _recette_secret(env)
    raw = env.get(GITHUB_TOKEN_ENV_VAR, "")
    if recipe == "" or not isinstance(raw, str) or raw.strip() == "":
        return False
    return recipe == raw.strip()


def _retry[T](call: Callable[[], T]) -> T | None:
    for _ in range(_ATTEMPTS):
        try:
            return call()
        except RecetteUnavailable:
            continue
        except ForgeError:
            continue
        except AttributeError:
            continue
    return None


def _text(client: object, name: str) -> str:
    value = _call(client, name)
    if not isinstance(value, str):
        raise RecetteUnavailable()
    return value


def _texts(client: object, name: str, *args: object) -> tuple[str, ...]:
    value = _call(client, name, *args)
    if not isinstance(value, tuple) or not all(isinstance(item, str) and _CODE.fullmatch(item) for item in value):
        raise RecetteUnavailable()
    return value


def _call(client: object, name: str, *args: object) -> object:
    method = getattr(client, name, None)
    if not callable(method):
        raise RecetteUnavailable()
    return method(*args)


def _prefix(accepted: bool) -> list[str]:
    if accepted:
        return []
    return ["chemin_verdict"]


def _write(path: Path, sha: str, scenario: str, ecarts: list[str]) -> None:
    payload = {
        "sha": sha if sha_ok(sha) else "",
        "scenario": scenario if _NOM.fullmatch(scenario) else "",
        "ecarts": [item for item in ecarts if _CODE.fullmatch(item)],
    }
    try:
        path.write_text(json.dumps(payload, ensure_ascii=True, sort_keys=True), encoding="utf-8")
    except OSError:
        _warn("indetermine")


def _forge_value(forge: object, name: str, *args: str) -> str:
    method = getattr(forge, name, None)
    if not callable(method):
        raise RecetteUnavailable()
    try:
        value = method(*args)
    except ForgeError:
        raise RecetteUnavailable() from None
    if not isinstance(value, str):
        raise RecetteUnavailable()
    return value


def _comment_codes(payload: object) -> tuple[str, ...]:
    if not isinstance(payload, list):
        return ()
    rows: list[str] = []
    for item in payload:
        if not isinstance(item, dict):
            continue
        body = item.get("body")
        if isinstance(body, str) and _CODE.fullmatch(body):
            rows.append(body)
    return tuple(rows)


def _publish_sha(
    env: Mapping[str, str],
    sha: str,
    client: object | None,
    factory: Callable[[Mapping[str, str]], object] | None,
) -> int:
    status = client if client is not None else _open_status(env, factory)
    if status is None:
        _journal("statut_illisible")
        return 1
    matched = _head_match(status, sha)
    if matched != 0:
        return matched
    if not _status_ready(status):
        _journal("statut_illisible")
        return 1
    posted = _send(status, sha, "success")
    if posted in {"statut_success", "statut_idempotent"}:
        return 0
    if posted == "statut_retry":
        return 2
    return 1


def _publish_block(env: Mapping[str, str]) -> str | None:
    if _prod(env):
        return "statut_refus"
    if _same_secret(env):
        return "statut_melange"
    if _names_real(env):
        return "statut_depot"
    return None


def _publish_path(argv: list[str] | None, root: Path) -> Path | None:
    args = [] if argv is None else argv
    if not args:
        return root / _VERDICT
    if len(args) != 2 or args[0] != "--verdict":
        return None
    if not isinstance(args[1], str) or args[1].startswith("-"):
        return None
    path, accepted = _verdict_path(args[1], root)
    if not accepted:
        return None
    return path


def _strict_verdict(path: Path) -> tuple[str, list[str]] | None:
    raw = _read_text(path)
    payload = None if raw is None else _json_object(raw)
    if raw is None or payload is None or set(payload) != {"ecarts", "scenario", "sha"}:
        return None
    body = _verdict_body(payload)
    if body is None:
        return None
    sha, scenario, ecarts = body
    expected = json.dumps(
        {"ecarts": ecarts, "scenario": scenario, "sha": sha},
        ensure_ascii=True,
        sort_keys=True,
    )
    if raw != expected:
        return None
    return sha, ecarts


def _read_text(path: Path) -> str | None:
    try:
        return path.read_text(encoding="utf-8")
    except OSError:
        return None


def _json_object(raw: str) -> dict[str, object] | None:
    try:
        payload = json.loads(raw)
    except json.JSONDecodeError:
        return None
    if not isinstance(payload, dict):
        return None
    return {str(key): value for key, value in payload.items()}


def _verdict_body(payload: Mapping[str, object]) -> tuple[str, str, list[str]] | None:
    sha = payload.get("sha")
    scenario = payload.get("scenario")
    ecarts = payload.get("ecarts")
    if not isinstance(sha, str) or not sha_ok(sha):
        return None
    if not isinstance(scenario, str) or _NOM.fullmatch(scenario) is None:
        return None
    if not isinstance(ecarts, list):
        return None
    if not all(isinstance(item, str) and _CODE.fullmatch(item) for item in ecarts):
        return None
    return sha, scenario, list(ecarts)


def _head_match(client: object, sha: str) -> int:
    current = _retry(lambda: _text(client, "head"))
    if current == sha:
        return 0
    if current is None:
        _warn("indetermine")
        return 2
    _journal("statut_avance")
    return 1


def _status_ready(client: object) -> bool:
    names = ("recette_status", "put_recette")
    return all(callable(getattr(client, name, None)) for name in names)


def _send(client: object, sha: str, state: str) -> str:
    if state not in _POSTED:
        return "statut_illisible"
    current = _status_now(client, sha)
    if current == "permission":
        _journal("statut_permission")
        return "statut_permission"
    if current == state:
        _journal("statut_idempotent")
        return "statut_idempotent"
    for _attempt in range(_ATTEMPTS):
        result = _status_put(client, sha, state)
        if result == "ok":
            _journal(_POSTED[state])
            return _POSTED[state]
        if result == "permission":
            _journal("statut_permission")
            return "statut_permission"
    _journal("statut_retry")
    return "statut_retry"


def _status_now(client: object, sha: str) -> str:
    try:
        value = _call(client, "recette_status", sha)
    except RecetteUnavailable:
        return "unavailable"
    except ForgeError:
        return "unavailable"
    if isinstance(value, str) and value in _READ_STATES:
        return value
    return "unavailable"


def _status_put(client: object, sha: str, state: str) -> str:
    try:
        value = _call(client, "put_recette", sha, state)
    except RecetteUnavailable:
        return "unavailable"
    except ForgeError:
        return "unavailable"
    if isinstance(value, str) and value in _PUT_RESULTS:
        return value
    return "unavailable"


def _journal(reason: str) -> None:
    if reason not in _STATUS_LOG:
        return
    if reason in _STATUS_WARN:
        _LOG.warning("event=recette reason=%s", reason)
        return
    _LOG.info("event=recette reason=%s", reason)


def _count_recette(scenario: Scenario, sha: str) -> None:
    """Un écart de recette compte une tentative par issue et par demande."""
    ledger = _LEDGER.get()
    note = getattr(ledger, "note", None)
    if not callable(note) or not sha_ok(sha):
        return
    moment = datetime.now(timezone.utc)
    for number, _state, _labels in scenario.issues:
        note(CorrectionRequest("issue", number, "recette", f"recette:{sha}:issue:{number}", moment))
    for number, _state, _head in scenario.pulls:
        note(CorrectionRequest("pull", number, "recette", f"recette:{sha}:pull:{number}", moment))


def _ledger(
    env: Mapping[str, str],
    repository: str,
) -> tuple[PostgresCorrectionStore | None, ConnectionProtocol | None]:
    raw = env.get(DATABASE_URL_ENV)
    if not isinstance(raw, str) or not raw.strip():
        return None, None
    try:
        connection = open_connection(DatabaseConfig.from_env(env))
    except ConfigurationError:
        _warn("sans_base")
        return None, None
    return PostgresCorrectionStore(connection, repository), connection


def _warn(reason: str) -> None:
    if reason in _WARN:
        _LOG.warning("event=recette reason=%s", reason)


def _open_client(
    env: Mapping[str, str],
    factory: Callable[[Mapping[str, str]], object] | None,
) -> object:
    clean = _without(env, _STATUS_KEYS)
    if _recette_secret(env) == "" or _same_secret(env):
        return _Silent()
    if factory is not None:
        return factory(clean)
    owner, repo = _recette_target(env)
    forge = GitHubForge(
        owner=owner,
        repo=repo,
        transport=github_http_transport,
        token=_recette_secret(env),
        environ=clean,
    )
    return _GitHubView(forge)


def _open_status(
    env: Mapping[str, str],
    factory: Callable[[Mapping[str, str]], object] | None,
) -> object | None:
    clean = _without(env, (_TOKEN,))
    if not _ci_ready(clean) or _same_secret(env):
        return None
    if factory is not None:
        return factory(clean)
    owner, repo = _target(env)
    if _NAME.fullmatch(f"{owner}/{repo}") is None:
        return None
    forge = GitHubForge(
        owner=owner,
        repo=repo,
        transport=github_http_transport,
        environ=clean,
    )
    return _GitHubView(forge)


def _without(env: Mapping[str, str], blocked: tuple[str, ...]) -> dict[str, str]:
    return {key: value for key, value in env.items() if key not in blocked}


def _recette_secret(env: Mapping[str, str]) -> str:
    raw = env.get(_TOKEN, "")
    if not isinstance(raw, str):
        return ""
    return raw.strip()


def _ci_ready(env: Mapping[str, str]) -> bool:
    if _filled(env, GITHUB_TOKEN_ENV_VAR):
        return True
    return all(_filled(env, key) for key in _STATUS_KEYS[1:])


def _filled(env: Mapping[str, str], key: str) -> bool:
    raw = env.get(key, "")
    return isinstance(raw, str) and raw.strip() != ""


class _Silent:
    """Aucun appel. Le jeton des statuts ne remplace pas celui de la passe."""

    def head(self) -> str:
        raise RecetteUnavailable()


class _GitHubView:
    """Lectures et remise. Les écritures ne partent qu'après le garde-fou."""

    def __init__(self, forge: GitHubForge) -> None:
        self._forge = forge

    def head(self) -> str:
        try:
            return self._forge.main_head()
        except ForgeError:
            raise RecetteUnavailable() from None

    def recette_status(self, sha: str) -> str:
        value = _forge_value(self._forge, "recette_status", sha)
        if value in _READ_STATES:
            return value
        raise RecetteUnavailable()

    def put_recette(self, sha: str, state: str) -> str:
        value = _forge_value(self._forge, "put_recette", sha, state)
        if value in _PUT_RESULTS:
            return value
        raise RecetteUnavailable()

    def decisions(self) -> tuple[str, ...]:
        found: list[str] = []
        for _number, _state, labels in self._issues():
            found.extend(label for label in labels if label in {"refus", "accepte"})
        return tuple(found)

    def statuses(self, sha: str) -> tuple[str, ...]:
        current = self._forge.current_status(sha)
        if isinstance(current, str) and _CODE.fullmatch(current):
            return (current,)
        return ()

    def journal(self) -> tuple[str, ...]:
        found: list[str] = []
        for number, _state, _labels in self._issues():
            found.extend(_comment_codes(self._forge.read_comments(number)))
        return tuple(found)

    def marked(self) -> bool:
        try:
            rows = self._forge.list_issues(state="all")
        except ForgeError:
            raise RecetteUnavailable() from None
        except AttributeError:
            raise RecetteUnavailable() from None
        return any(
            _brief_gap(getattr(item, "labels", ()), getattr(item, "body", None)) for item in rows
        )

    def issue(self, number: int) -> None:
        try:
            found = self._forge.get_issue(number)
        except RecetteUnreadable:
            raise
        except ForgeError:
            raise RecetteUnavailable() from None
        if _brief_gap(getattr(found, "labels", ()), getattr(found, "body", None)):
            raise RecetteUnreadable()

    def restore(self, issues: IssueSnap, pulls: PullSnap) -> str:
        managed = frozenset(label for _number, _state, labels in issues for label in labels)
        self._write_issues(issues, managed)
        if self._heads_differ(pulls):
            return "tete"
        return "ok"

    def _write_issues(self, desired: IssueSnap, managed: frozenset[str]) -> None:
        for number, state, labels in desired:
            current = self._issue_row(number)
            target = _kept_labels(() if current is None else current[2], labels, managed)
            if _same_issue(current, state, target):
                continue
            if not _confirmed(lambda: self._forge.write_issue(number, state, target)):
                raise RecetteUnavailable()
            fresh = self._issue_row(number)
            if not _same_issue(fresh, state, target):
                raise RecetteUnavailable()

    def _heads_differ(self, desired: PullSnap) -> bool:
        gap = False
        for number, state, head in desired:
            current = self._pull_row(number)
            if current is None or current[1] != state:
                if not _confirmed(lambda: self._forge.write_pull(number, state)):
                    raise RecetteUnavailable()
            fresh = self._pull_row(number)
            if fresh is None or fresh[1] != state:
                raise RecetteUnavailable()
            if fresh[2] != head:
                gap = True
        return gap

    def _issue_row(self, number: int) -> tuple[int, str, tuple[str, ...]] | None:
        for row in self._issues():
            if row[0] == number:
                return row
        return None

    def _pull_row(self, number: int) -> tuple[int, str, str] | None:
        for row in self._pulls():
            if row[0] == number:
                return row
        return None

    def _issues(self) -> IssueSnap:
        rows: list[tuple[int, str, tuple[str, ...]]] = []
        for item in self._forge.list_issues(state="all"):
            labels = tuple(label for label in item.labels if isinstance(label, str) and label.strip())
            state = item.state if item.state in {"open", "closed"} else "open"
            rows.append((item.number, state, labels))
        return tuple(rows)

    def _pulls(self) -> PullSnap:
        rows: list[tuple[int, str, str]] = []
        for item in self._forge.agent_pulls():
            if sha_ok(item.sha) and item.state in {"open", "closed"}:
                rows.append((item.number, item.state, item.sha))
        return tuple(rows)
