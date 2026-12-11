"""Adaptateur GitHub par délégation à un transport injecté.

``GitHubForge`` construit la requête et la donne à une fonction. Sans cette
fonction, aucun appel n'a lieu. ``github_http_transport`` envoie une requête
déjà préparée à l'API publique et rend le JSON reçu. Si les trois
variables d'application sont présentes, l'appel utilise le jeton
d'installation. Sinon, il reprend l'argument ou ``GITHUB_TOKEN`` au moment
de l'appel, jamais une constante. Aucun jeton n'est journalisé ni placé
dans une représentation.
"""

from __future__ import annotations

import json
import os
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from typing import Any

from brain_core.statut import (
    CONTEXT,
    AgentPull,
    ForeignCheck,
    agent_branch,
    conclusion_of,
    sha_ok,
)
from brain_core.forge.app_token import InstallationTokens
from brain_core.contracts.mission import MISSION_GO_LABEL
from brain_core.identities import mission_go_actor_from_events
from brain_core.forge.ports import (
    ForgeComment,
    ForgeError,
    ForgeIssue,
    PullRequestResult,
    actor_facts,
    parse_updated_at,
    validate_pull_request_branches,
)


GITHUB_TOKEN_ENV_VAR = "GITHUB_TOKEN"  # nosec B105 # nom de variable
RECETTE_CONTEXT = "brain-pro-ci/recette"
_RECETTE_TEXT = {
    "success": "sans_ecart",
    "failure": "avec_ecarts",
    "error": "indetermine",
}


class MissingGitHubTokenError(ForgeError):
    """Levée lorsqu'aucun jeton GitHub n'est disponible au moment de l'appel."""


class GitHubApiError(ForgeError):
    """Erreur d'appel, sans reprendre le jeton dans le message."""


_PUBLIC_API = "https://api.github.com"


@dataclass(frozen=True)
class TransportRequest:
    """Requête abstraite transmise au transport callable injecté."""

    method: str
    path: str
    headers: Mapping[str, str]
    params: Mapping[str, str] = field(default_factory=dict)
    json_body: Mapping[str, Any] | None = None

    def __repr__(self) -> str:
        redacted_headers = {
            key: ("***" if key.lower() == "authorization" else value)
            for key, value in self.headers.items()
        }
        return (
            f"TransportRequest(method={self.method!r}, path={self.path!r}, "
            f"headers={redacted_headers!r}, params={dict(self.params)!r}, "
            f"json_body={self.json_body!r})"
        )


GitHubTransport = Callable[[TransportRequest], Any]


def join(base: str, path: str) -> str:
    """Joint la base de l'API publique et le chemin déjà construit."""
    if path.startswith(("http://", "https://", "//")):
        raise ForgeError("Le transport n'accepte qu'un chemin déjà préparé.")
    left = base if base.endswith("/") else f"{base}/"
    right = path[1:] if path.startswith("/") else path
    return urllib.parse.urljoin(left, right)


def github_http_transport(
    request: TransportRequest,
    *,
    opener: Callable[[urllib.request.Request], Any] | None = None,
) -> Any:
    """Envoie la requête déjà préparée.

    L'envoi réel construit ``urllib.request.Request`` puis appelle ``urlopen``
    et lit le corps. Une réponse HTTP en erreur rend quand même le statut et
    le corps. Une autre erreur devient une exception dont le message ne
    contient pas le jeton. L'ouvreur injecté sert aux essais : aucun essai
    n'ouvre de connexion.
    """
    if not isinstance(request, TransportRequest):
        raise TypeError("Le transport attend une requête déjà préparée.")
    url = join(_PUBLIC_API, request.path)
    if request.params:
        url = f"{url}?{urllib.parse.urlencode(request.params)}"
    headers = {str(key): str(value) for key, value in request.headers.items()}
    data: bytes | None = None
    if request.json_body is not None:
        data = json.dumps(request.json_body).encode("utf-8")
        headers.setdefault("Content-Type", "application/json")
    http_request = urllib.request.Request(
        url,
        data=data,
        headers=headers,
        method=request.method,
    )
    secret = _secret_from_headers(request.headers)
    send = urllib.request.urlopen if opener is None else opener
    response: Any = None
    try:
        response = send(http_request)
        raw = response.read()
    except urllib.error.HTTPError as exc:
        return _http_error_result(exc, secret)
    except Exception as exc:
        raise GitHubApiError(_redact(str(exc), secret)) from None
    finally:
        closer = getattr(response, "close", None)
        if callable(closer):
            closer()
    try:
        parsed: Any = json.loads(_as_text(raw))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise GitHubApiError(_redact(str(exc), secret)) from None
    return parsed


def _http_error_result(exc: urllib.error.HTTPError, secret: str) -> dict[str, Any]:
    try:
        raw = exc.read()
    except Exception as read_error:
        raise GitHubApiError(_redact(str(read_error), secret)) from None
    finally:
        exc.close()
    try:
        body = _as_text(raw)
    except UnicodeDecodeError as decode_error:
        raise GitHubApiError(_redact(str(decode_error), secret)) from None
    return {"status": int(exc.code), "body": body}


def _as_text(raw: object) -> str:
    if isinstance(raw, str):
        return raw
    if isinstance(raw, bytes):
        return raw.decode("utf-8")
    if isinstance(raw, bytearray | memoryview):
        return bytes(raw).decode("utf-8")
    raise GitHubApiError("Le corps reçu n'est pas un texte.")


def _secret_from_headers(headers: Mapping[str, str]) -> str:
    for key, value in headers.items():
        if str(key).lower() != "authorization":
            continue
        text = str(value).strip()
        prefix = "bearer "
        if text.lower().startswith(prefix):
            return text[len(prefix):].strip()
        return text
    return ""


def _redact(message: str, secret: str) -> str:
    if not secret:
        return message
    return message.replace(secret, "***")


def _issue_payload(payload: object) -> Mapping[str, object]:
    if not isinstance(payload, Mapping):
        raise ForgeError("Réponse GitHub invalide : issue illisible.")
    return payload


def _payload_number(raw: Mapping[str, object]) -> int:
    number = raw.get("number")
    if type(number) is not int:
        raise ForgeError("Réponse GitHub invalide : numéro d'issue illisible.")
    return number


def _with_events(
    raw: Mapping[str, object],
    timeline: tuple[Mapping[str, object], ...],
) -> dict[str, object]:
    merged = dict(raw)
    merged["events"] = list(timeline)
    return merged


def _issue_from_timeline(
    raw: Mapping[str, object],
    timeline: tuple[Mapping[str, object], ...],
) -> ForgeIssue:
    """Passe la chronologie au parseur. Sans login, l'acteur d'étiquette reste vide."""
    issue = _parse_github_issue(_with_events(raw, timeline))
    if MISSION_GO_LABEL in issue.labels and issue.mission_go_actor is None:
        return replace(issue, mission_go_actor="")
    return issue


def _parse_github_issue(raw: Mapping[str, Any]) -> ForgeIssue:
    user = raw.get("user")
    author = ""
    if isinstance(user, Mapping) and isinstance(user.get("login"), str):
        author = user["login"]
    elif isinstance(raw.get("author"), str):
        author = raw["author"]
    if not author:
        raise ForgeError("Réponse GitHub invalide : auteur d'issue introuvable.")
    raw_labels = raw.get("labels") or ()
    labels = tuple(
        item["name"]
        if isinstance(item, Mapping) and isinstance(item.get("name"), str)
        else str(item)
        for item in raw_labels
    )
    events = raw.get("events")
    timeline: tuple[Mapping[str, object], ...] = ()
    if isinstance(events, list):
        timeline = tuple(item for item in events if isinstance(item, Mapping))
    return ForgeIssue(
        number=int(raw["number"]),
        title=str(raw["title"]),
        body=str(raw.get("body") or ""),
        author=author,
        state=str(raw.get("state") or "open"),
        labels=labels,
        is_pull_request="pull_request" in raw,
        updated_at=parse_updated_at(raw.get("updated_at")),
        actors=actor_facts(raw),
        mission_go_actor=mission_go_actor_from_events(timeline, label=MISSION_GO_LABEL),
    )


def _parse_github_comment(
    raw: Mapping[str, Any],
    *,
    issue_number: int,
) -> ForgeComment:
    user = raw.get("user")
    author = ""
    if isinstance(user, Mapping) and isinstance(user.get("login"), str):
        author = user["login"]
    elif isinstance(raw.get("author"), str):
        author = raw["author"]
    if not author:
        raise ForgeError("Réponse GitHub invalide : auteur de commentaire introuvable.")
    return ForgeComment(
        comment_id=int(raw["id"]),
        issue_number=issue_number,
        author=author,
        body=str(raw.get("body") or ""),
    )


class GitHubForge:
    """Adaptateur GitHub implémentant le protocole ``Forge`` via un transport injecté."""

    def __init__(
        self,
        *,
        owner: str,
        repo: str,
        transport: GitHubTransport,
        token: str | None = None,
        environ: Mapping[str, str] | None = None,
    ) -> None:
        if not owner.strip() or not repo.strip():
            raise ValueError(
                "Le propriétaire et le nom du dépôt GitHub doivent être renseignés."
            )
        if not callable(transport):
            raise TypeError(
                "Le transport GitHub injecté doit être un objet appelable."
            )
        self._owner = owner.strip()
        self._repo = repo.strip()
        self._transport = transport
        self._token = token
        self._environ = environ
        self._apps = InstallationTokens()

    def __repr__(self) -> str:
        return f"GitHubForge(owner={self._owner!r}, repo={self._repo!r})"

    @property
    def owner(self) -> str:
        return self._owner

    @property
    def repo(self) -> str:
        return self._repo

    def _resolve_token(self) -> str:
        env = os.environ if self._environ is None else self._environ
        minted = self._apps.bearer(env, self._send_exchange)
        if minted:
            return minted
        if self._token is not None and self._token.strip():
            return self._token.strip()
        env_token = env.get(GITHUB_TOKEN_ENV_VAR, "").strip()
        if env_token:
            return env_token
        raise MissingGitHubTokenError(
            "Aucun jeton GitHub disponible : fournissez un jeton en argument ou "
            f"définissez la variable d'environnement {GITHUB_TOKEN_ENV_VAR}."
        )

    def _send_exchange(self, path: str, signed: str) -> object:
        headers = {
            "Accept": "application/vnd.github+json",
            "Authorization": f"Bearer {signed}",
        }
        request = TransportRequest(method="POST", path=path, headers=headers)
        return self._transport(request)

    def _request(
        self,
        *,
        method: str,
        path: str,
        params: Mapping[str, str] | None = None,
        json_body: Mapping[str, Any] | None = None,
    ) -> Any:
        token = self._resolve_token()
        headers = {
            "Accept": "application/vnd.github+json",
            "Authorization": f"Bearer {token}",
        }
        request = TransportRequest(
            method=method,
            path=path,
            headers=headers,
            params=dict(params or {}),
            json_body=json_body,
        )
        return self._transport(request)

    def read_json(self, path: str, params: Mapping[str, str] | None = None) -> object:
        return self._request(method="GET", path=path, params=params)

    def _read_issue_timeline(self, number: int) -> tuple[Mapping[str, object], ...]:
        """Lit la chronologie GitHub de l'issue."""
        payload = self._request(
            method="GET",
            path=f"/repos/{self._owner}/{self._repo}/issues/{number}/timeline",
            params={"per_page": "100"},
        )
        if not isinstance(payload, list):
            raise ForgeError("Réponse GitHub invalide : chronologie illisible.")
        return tuple(item for item in payload if isinstance(item, Mapping))

    def list_issues(
        self,
        *,
        state: str = "open",
        labels: Sequence[str] | None = None,
    ) -> list[ForgeIssue]:
        """Liste les issues du dépôt et lit la chronologie de chacune."""
        params: dict[str, str] = {"state": state}
        if labels:
            params["labels"] = ",".join(labels)
        payload = self._request(
            method="GET",
            path=f"/repos/{self._owner}/{self._repo}/issues",
            params=params,
        )
        if not isinstance(payload, list):
            raise ForgeError("Réponse GitHub invalide : liste d'issues illisible.")
        issues: list[ForgeIssue] = []
        for item in payload:
            raw = _issue_payload(item)
            timeline = self._read_issue_timeline(_payload_number(raw))
            issues.append(_issue_from_timeline(raw, timeline))
        return issues

    def get_issue(self, number: int) -> ForgeIssue:
        """Récupère une issue GitHub et lit sa chronologie."""
        payload = self._request(
            method="GET",
            path=f"/repos/{self._owner}/{self._repo}/issues/{number}",
        )
        timeline = self._read_issue_timeline(number)
        return _issue_from_timeline(_issue_payload(payload), timeline)

    def read_check_runs(self, commit_sha: str) -> Any:
        """Lit l'état des contrôles d'un commit par le transport injecté."""
        return self._request(
            method="GET",
            path=f"/repos/{self._owner}/{self._repo}/commits/{commit_sha}/check-runs",
        )

    def read_reviews(self, pull_number: int) -> Any:
        """Lit les revues d'une demande par le transport injecté."""
        return self._request(
            method="GET",
            path=f"/repos/{self._owner}/{self._repo}/pulls/{pull_number}/reviews",
        )

    def read_comments(self, issue_number: int) -> Any:
        """Lit les commentaires déjà écrits, pour reconnaître un marqueur."""
        return self._request(
            method="GET",
            path=f"/repos/{self._owner}/{self._repo}/issues/{issue_number}/comments",
        )

    def create_issue(
        self,
        *,
        title: str,
        body: str,
        labels: Sequence[str] = (),
    ) -> ForgeIssue:
        """Crée une issue sur GitHub."""
        payload = self._request(
            method="POST",
            path=f"/repos/{self._owner}/{self._repo}/issues",
            json_body={
                "title": title,
                "body": body,
                "labels": list(labels),
            },
        )
        return _parse_github_issue(payload)

    def add_comment(self, issue_number: int, body: str) -> ForgeComment:
        """Ajoute un commentaire sur une issue GitHub."""
        payload = self._request(
            method="POST",
            path=f"/repos/{self._owner}/{self._repo}/issues/{issue_number}/comments",
            json_body={"body": body},
        )
        return _parse_github_comment(payload, issue_number=issue_number)

    def open_pull_request(
        self,
        *,
        title: str,
        body: str,
        head: str,
        base: str,
    ) -> PullRequestResult:
        """Ouvre une pull request sur GitHub en refusant ``head == base``."""
        validate_pull_request_branches(head=head, base=base)
        payload = self._request(
            method="POST",
            path=f"/repos/{self._owner}/{self._repo}/pulls",
            json_body={
                "title": title,
                "body": body,
                "head": head,
                "base": base,
            },
        )
        return PullRequestResult(
            number=int(payload["number"]),
            title=str(payload.get("title") or title),
            head=head,
            base=base,
            state=str(payload.get("state") or "open"),
        )

    def main_head(self) -> str:
        """SHA de la branche main au moment de cet appel."""
        payload = self._request(
            method="GET",
            path=f"/repos/{self._owner}/{self._repo}/commits/main",
        )
        if not isinstance(payload, dict) or type(payload.get("status")) is int:
            raise ForgeError("La tête de main est illisible.")
        sha = payload.get("sha")
        if not isinstance(sha, str) or not sha_ok(sha):
            raise ForgeError("La tête de main est illisible.")
        return sha

    def agent_pulls(self) -> tuple[AgentPull, ...]:
        """Demandes d'agent, sans titre ni corps."""
        payload = self._request(
            method="GET",
            path=f"/repos/{self._owner}/{self._repo}/pulls",
            params={"state": "all", "per_page": "100"},
        )
        if not isinstance(payload, list):
            return ()
        built = [_pull(item) for item in payload]
        return tuple(item for item in built if item is not None)

    def foreign_checks(self, sha: str) -> tuple[ForeignCheck, ...]:
        """Contrôles autres que le statut de vérification."""
        if not sha_ok(sha):
            return ()
        payload = self._request(
            method="GET",
            path=f"/repos/{self._owner}/{self._repo}/commits/{sha}/check-runs",
        )
        if not isinstance(payload, dict):
            return ()
        runs = payload.get("check_runs")
        if not isinstance(runs, list):
            return ()
        built = [_check(item) for item in runs]
        return tuple(item for item in built if item is not None)

    def current_status(self, sha: str) -> str | None:
        """Dernier état du contexte, ou None s'il est absent."""
        if not sha_ok(sha):
            return None
        payload = self._request(
            method="GET",
            path=f"/repos/{self._owner}/{self._repo}/commits/{sha}/statuses",
        )
        if not isinstance(payload, list):
            return None
        for item in payload:
            state = _context_state(item)
            if state is not None:
                return state
        return None

    def write_issue(self, number: int, state: str, labels: tuple[str, ...]) -> str:
        """Remet l'état et les étiquettes. Rend ok ou unavailable."""
        if number < 1 or state not in {"open", "closed"}:
            return "unavailable"
        payload = self._request(
            method="PATCH",
            path=f"/repos/{self._owner}/{self._repo}/issues/{number}",
            json_body={"state": state, "labels": list(labels)},
        )
        return _write_result(payload)

    def write_pull(self, number: int, state: str) -> str:
        """Remet l'état seul. L'API ignore la tête, elle n'est pas envoyée."""
        if number < 1 or state not in {"open", "closed"}:
            return "unavailable"
        payload = self._request(
            method="PATCH",
            path=f"/repos/{self._owner}/{self._repo}/pulls/{number}",
            json_body={"state": state},
        )
        return _write_result(payload)

    def put_status(self, sha: str, state: str) -> str:
        """Pose le contexte. Rend ok, permission ou unavailable."""
        if not sha_ok(sha) or state not in {"success", "failure"}:
            return "unavailable"
        description = "controles_passes" if state == "success" else "controles_echoues"
        return self._post_status(sha, state, CONTEXT, description)

    def recette_status(self, sha: str) -> str:
        """Dernier état du contexte de recette, ou un code d'échec."""
        if not sha_ok(sha):
            return "unavailable"
        try:
            payload = self._request(
                method="GET",
                path=f"/repos/{self._owner}/{self._repo}/commits/{sha}/statuses",
            )
        except ForgeError:
            return "unavailable"
        return _context_code(payload, RECETTE_CONTEXT)

    def put_recette(self, sha: str, state: str) -> str:
        """Pose le contexte de recette. Rend ok, permission ou unavailable."""
        description = _RECETTE_TEXT.get(state, "")
        if not sha_ok(sha) or description == "":
            return "unavailable"
        return self._post_status(sha, state, RECETTE_CONTEXT, description)

    def _post_status(self, sha: str, state: str, context: str, description: str) -> str:
        try:
            payload = self._request(
                method="POST",
                path=f"/repos/{self._owner}/{self._repo}/statuses/{sha}",
                json_body={"state": state, "context": context, "description": description},
            )
        except ForgeError:
            return "unavailable"
        return _put_result(payload, context)


def _pull(item: object) -> AgentPull | None:
    if not isinstance(item, dict):
        return None
    number = item.get("number")
    head = item.get("head")
    if type(number) is not int or number <= 0 or not isinstance(head, dict):
        return None
    ref = head.get("ref")
    sha = head.get("sha")
    if not isinstance(ref, str) or not agent_branch(ref):
        return None
    if not isinstance(sha, str) or not sha_ok(sha):
        return None
    merged_at = item.get("merged_at")
    merged = item.get("merged") is True or (isinstance(merged_at, str) and bool(merged_at.strip()))
    raw_state = item.get("state")
    state = raw_state if raw_state in {"open", "closed"} else ("closed" if merged else "open")
    return AgentPull(number=number, sha=sha, head=ref, merged=merged, state=state)


def _check(item: object) -> ForeignCheck | None:
    if not isinstance(item, dict):
        return None
    name = item.get("name")
    if not isinstance(name, str) or not name.strip() or name == CONTEXT or "://" in name:
        return None
    return ForeignCheck(name=name, conclusion=conclusion_of(item.get("status"), item.get("conclusion")))


def _context_state(item: object, context: str = CONTEXT) -> str | None:
    if not isinstance(item, dict) or item.get("context") != context:
        return None
    state = item.get("state")
    if state in {"success", "failure", "error", "pending"}:
        return str(state)
    return None


def _context_code(payload: object, context: str) -> str:
    http = _http_code(payload)
    if http != "":
        return http
    if not isinstance(payload, list):
        return "unavailable"
    for item in payload:
        state = _context_state(item, context)
        if state is not None:
            return state
    return "absent"


def _http_code(payload: object) -> str:
    if not isinstance(payload, dict):
        return ""
    code = payload.get("status")
    if type(code) is not int or "context" in payload:
        return ""
    if code in {401, 403}:
        return "permission"
    return "unavailable"


def _write_result(payload: object) -> str:
    """Une erreur HTTP, portée par un statut entier, n'est pas une remise."""
    if not isinstance(payload, dict):
        return "unavailable"
    code = payload.get("status")
    if type(code) is int:
        return "unavailable"
    if type(payload.get("number")) is int and payload.get("state") in {"open", "closed"}:
        return "ok"
    return "unavailable"


def _put_result(payload: object, context: str = CONTEXT) -> str:
    if not isinstance(payload, dict):
        return "unavailable"
    http = _http_code(payload)
    if http != "":
        return http
    allowed = ("success", "failure") if context == CONTEXT else ("success", "failure", "error")
    if payload.get("context") == context and payload.get("state") in allowed:
        return "ok"
    return "unavailable"
