"""Adaptateur GitHub par délégation à un transport injecté.

``GitHubForge`` construit la requête et la donne à une fonction. Sans cette
fonction, aucun appel n'a lieu. ``github_http_transport`` envoie une requête
déjà préparée à l'API publique et rend le JSON reçu. Le jeton provient
uniquement de l'argument ou de la variable d'environnement ``GITHUB_TOKEN``
au moment de l'appel, jamais d'une constante. Il n'est ni journalisé, ni
placé dans une représentation.
"""

from __future__ import annotations

import json
import os
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from brain_core.forge.ports import (
    ForgeComment,
    ForgeError,
    ForgeIssue,
    PullRequestResult,
    actor_facts,
    parse_updated_at,
    validate_pull_request_branches,
)


GITHUB_TOKEN_ENV_VAR = "GITHUB_TOKEN"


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

    def __repr__(self) -> str:
        return f"GitHubForge(owner={self._owner!r}, repo={self._repo!r})"

    def _resolve_token(self) -> str:
        if self._token is not None and self._token.strip():
            return self._token.strip()
        env = os.environ if self._environ is None else self._environ
        env_token = env.get(GITHUB_TOKEN_ENV_VAR, "").strip()
        if env_token:
            return env_token
        raise MissingGitHubTokenError(
            "Aucun jeton GitHub disponible : fournissez un jeton en argument ou "
            f"définissez la variable d'environnement {GITHUB_TOKEN_ENV_VAR}."
        )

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

    def list_issues(
        self,
        *,
        state: str = "open",
        labels: Sequence[str] | None = None,
    ) -> list[ForgeIssue]:
        """Liste les issues du dépôt GitHub."""
        params: dict[str, str] = {"state": state}
        if labels:
            params["labels"] = ",".join(labels)
        payload = self._request(
            method="GET",
            path=f"/repos/{self._owner}/{self._repo}/issues",
            params=params,
        )
        return [_parse_github_issue(item) for item in payload]

    def get_issue(self, number: int) -> ForgeIssue:
        """Récupère une issue GitHub par son numéro."""
        payload = self._request(
            method="GET",
            path=f"/repos/{self._owner}/{self._repo}/issues/{number}",
        )
        return _parse_github_issue(payload)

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
