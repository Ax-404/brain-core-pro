"""Contrôle avant déploiement, en lecture seule.

Le SHA doit être la tête de main. Le job ``test``, ``brain-pro-ci/verification``
et ``brain-pro-ci/recette`` valent success. La liste des migrations est
complète. La recette reste exigée. Aucune écriture.
"""

from __future__ import annotations

import logging
import os
import re
import sys
from collections.abc import Mapping, Sequence

from brain_core.forge.github import (
    RECETTE_CONTEXT,
    GitHubForge,
    GitHubTransport,
    MissingGitHubTokenError,
    github_http_transport,
)
from brain_core.forge.ports import ForgeError
from brain_core.persistence.errors import MigrationError
from brain_core.persistence.migrations import assert_migration_names
from brain_core.statut import CONTEXT, conclusion_of, sha_ok


_LOG = logging.getLogger("brain_core.controle")
_OWNER = "BRAIN_GITHUB_OWNER"
_REPO = "BRAIN_GITHUB_REPOSITORY"
_JOB = "test"
_SQL = "src/brain_core/persistence/sql"
_PAGE = {"per_page": "100"}
_SEGMENT = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,80}$")
_KINDS = {"failure": "echec", "error": "echec", "pending": "attente", "absent": "absent"}
_HTTP = {401: "refus", 403: "refus", 404: "absent"}
_KNOWN = frozenset(
    {
        "ok",
        "usage",
        "depot",
        "tete",
        "refus",
        "illisible",
        "jeton",
        "migrations",
        "job_absent",
        "job_echec",
        "job_attente",
        "verification_absent",
        "verification_echec",
        "verification_attente",
        "recette_absent",
        "recette_echec",
        "recette_attente",
    }
)
_RAISED = frozenset({"refus", "illisible", "jeton"})


class ControleErreur(Exception):
    """Lecture impossible. Le message est un motif fixe, jamais un jeton."""

    def __init__(self, reason: str) -> None:
        self.reason = reason if reason in _RAISED else "illisible"
        super().__init__(self.reason)


def evaluate(sha: str, lecture: object) -> tuple[str, ...]:
    """Motifs manquants. Vide seulement si chaque point est réuni, recette comprise."""
    if not isinstance(sha, str) or not sha_ok(sha):
        return ("usage",)
    try:
        return _collect(sha, lecture)
    except ControleErreur as exc:
        return (_fixed(exc.reason),)


def main(
    argv: list[str] | None = None,
    *,
    environ: Mapping[str, str] | None = None,
    lecture: object | None = None,
    transport: GitHubTransport | None = None,
) -> int:
    """Rend 0 si le SHA tient, 1 sinon. N'écrit rien."""
    _ensure_log()
    sha = _cli(argv)
    if sha is None:
        _log("usage")
        return 1
    reader = _reader(environ, lecture, transport)
    if reader is None:
        _log("depot")
        return 1
    return _finish(evaluate(sha, reader))


def console(argv: list[str] | None = None, *, environ: Mapping[str, str] | None = None) -> None:
    """Point d'entrée installable. Sans argument, lit la ligne et l'environnement."""
    args = list(sys.argv[1:]) if argv is None else list(argv)
    source = os.environ if environ is None else environ
    raise SystemExit(main(args, environ=source))


def _collect(sha: str, lecture: object) -> tuple[str, ...]:
    reasons: list[str] = []
    if _sha(_invoke(lecture, "main_head")) != sha:
        reasons.append("tete")
    reasons.extend(_points(sha, lecture))
    if not _complete(_invoke(lecture, "migrations", sha)):
        reasons.append("migrations")
    return tuple(reasons)


def _points(sha: str, lecture: object) -> tuple[str, ...]:
    found: list[str] = []
    for reason in (
        _point("job", _invoke(lecture, "job", sha)),
        _point("verification", _invoke(lecture, "verification", sha)),
        _point("recette", _invoke(lecture, "recette", sha)),
    ):
        if reason:
            found.append(reason)
    return tuple(found)


def _point(prefix: str, state: object) -> str:
    if state == "success":
        return ""
    if not isinstance(state, str):
        raise ControleErreur("illisible")
    kind = _KINDS.get(state, "")
    reason = f"{prefix}_{kind}"
    if kind == "" or reason not in _KNOWN:
        raise ControleErreur("illisible")
    return reason


def _complete(names: object) -> bool:
    if isinstance(names, str) or not isinstance(names, Sequence):
        return False
    for item in names:
        if not isinstance(item, str):
            return False
    try:
        assert_migration_names(names)
    except MigrationError:
        return False
    return True


def _invoke(lecture: object, name: str, *args: str) -> object:
    method = getattr(lecture, name, None)
    if not callable(method):
        raise ControleErreur("illisible")
    try:
        result: object = method(*args)
    except ControleErreur:
        raise
    except ForgeError:
        raise ControleErreur("illisible") from None
    return result


def _sha(value: object) -> str:
    if isinstance(value, str) and sha_ok(value):
        return value
    raise ControleErreur("illisible")


def _finish(reasons: tuple[str, ...]) -> int:
    if not reasons:
        _log("ok")
        return 0
    for reason in reasons:
        _log(reason)
    return 1


def _cli(argv: list[str] | None) -> str | None:
    args = [] if argv is None else argv
    if len(args) != 1 or not isinstance(args[0], str) or not sha_ok(args[0]):
        return None
    return args[0]


def _reader(
    environ: Mapping[str, str] | None,
    lecture: object | None,
    transport: GitHubTransport | None,
) -> object | None:
    if lecture is not None:
        return lecture
    source = os.environ if environ is None else environ
    return open_lecture(source, transport)


def open_lecture(
    env: Mapping[str, str], transport: GitHubTransport | None = None
) -> _GitHubLecture | None:
    """Lecture forge en lecture seule, mêmes identifiants que ``controle``."""
    return _open(env, transport)


def _open(env: Mapping[str, str], transport: GitHubTransport | None) -> _GitHubLecture | None:
    owner = _segment(env.get(_OWNER, ""))
    repo = _segment(env.get(_REPO, ""))
    if owner == "" or repo == "":
        return None
    chosen = github_http_transport if transport is None else transport
    forge = GitHubForge(owner=owner, repo=repo, transport=chosen, environ=env)
    return _GitHubLecture(forge)


def _segment(value: object) -> str:
    if not isinstance(value, str):
        return ""
    text = value.strip()
    if _SEGMENT.fullmatch(text) is None:
        return ""
    return text


def _log(reason: str) -> None:
    fixed = _fixed(reason)
    if fixed == "ok":
        _LOG.info("event=controle reason=%s", fixed)
        return
    _LOG.warning("event=controle reason=%s", fixed)


def _fixed(reason: str) -> str:
    if reason in _KNOWN:
        return reason
    return "illisible"


def _ensure_log() -> None:
    if _LOG.handlers:
        return
    _LOG.setLevel(logging.INFO)
    _LOG.propagate = False
    handler = logging.StreamHandler(sys.stderr)
    handler.setFormatter(logging.Formatter("%(levelname)s %(name)s %(message)s"))
    _LOG.addHandler(handler)


class _GitHubLecture:
    """Lectures GET. Le jeton reste dans l'adaptateur."""

    def __init__(self, forge: GitHubForge) -> None:
        self._forge = forge

    def main_head(self) -> str:
        payload = self._read(self._path("commits/main"))
        _refuse(payload)
        return _head_sha(payload)

    def job(self, sha: str) -> str:
        payload = self._read(self._path(f"commits/{sha}/check-runs"), _PAGE)
        _refuse(payload)
        return _job(payload)

    def verification(self, sha: str) -> str:
        return self._context(sha, CONTEXT)

    def recette(self, sha: str) -> str:
        return self._context(sha, RECETTE_CONTEXT)

    def migrations(self, sha: str) -> tuple[str, ...]:
        payload = self._read(self._path(f"contents/{_SQL}"), {"ref": sha, "per_page": "100"})
        kind = _http(payload)
        if kind == "absent":
            return ()
        if kind:
            raise ControleErreur(kind)
        return _filenames(payload)

    def _context(self, sha: str, context: str) -> str:
        payload = self._read(self._path(f"commits/{sha}/statuses"), _PAGE)
        _refuse(payload)
        return _latest(payload, context)

    def _path(self, suffix: str) -> str:
        return f"/repos/{self._forge.owner}/{self._forge.repo}/{suffix}"

    def _read(self, path: str, params: Mapping[str, str] | None = None) -> object:
        try:
            return self._forge.read_json(path, params)
        except MissingGitHubTokenError:
            raise ControleErreur("jeton") from None
        except ForgeError:
            raise ControleErreur("illisible") from None


def _head_sha(payload: object) -> str:
    if not isinstance(payload, dict):
        raise ControleErreur("illisible")
    sha = payload.get("sha")
    if not isinstance(sha, str) or not sha_ok(sha):
        raise ControleErreur("illisible")
    return sha


def _job(payload: object) -> str:
    if not isinstance(payload, dict):
        raise ControleErreur("illisible")
    runs = payload.get("check_runs")
    total = payload.get("total_count")
    if not isinstance(runs, list) or type(total) is not int or total != len(runs):
        raise ControleErreur("illisible")
    return _named(runs)


def _named(runs: list[object]) -> str:
    states = [state for state in (_run(item) for item in runs) if state]
    if not states:
        return "absent"
    if "failure" in states:
        return "failure"
    if any(item != "success" for item in states):
        return "pending"
    return "success"


def _run(item: object) -> str:
    if not isinstance(item, dict) or item.get("name") != _JOB:
        return ""
    return conclusion_of(item.get("status"), item.get("conclusion"))


def _latest(payload: object, context: str) -> str:
    if not isinstance(payload, list):
        raise ControleErreur("illisible")
    for item in payload:
        state = _item_state(item, context)
        if state:
            return state
    return "absent"


def _item_state(item: object, context: str) -> str:
    if not isinstance(item, dict) or item.get("context") != context:
        return ""
    state = item.get("state")
    if state in {"success", "failure", "error", "pending"}:
        return str(state)
    return ""


def _filenames(payload: object) -> tuple[str, ...]:
    if not isinstance(payload, list):
        raise ControleErreur("illisible")
    found = [_file_name(item) for item in payload]
    return tuple(name for name in found if name)


def _file_name(item: object) -> str:
    if not isinstance(item, dict) or item.get("type") != "file":
        return ""
    name = item.get("name")
    if not isinstance(name, str):
        return ""
    return name


def _refuse(payload: object) -> None:
    kind = _http(payload)
    if kind:
        raise ControleErreur(kind)


def _http(payload: object) -> str:
    if not isinstance(payload, dict) or "context" in payload:
        return ""
    code = payload.get("status")
    if type(code) is not int:
        return ""
    mapped = _HTTP.get(code, "")
    if mapped:
        return mapped
    return "illisible"
