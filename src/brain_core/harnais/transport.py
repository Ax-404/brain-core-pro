"""Transport urllib du harnais.

La clé est lue dans ``CURSOR_API_KEY`` au moment de l'appel. Elle n'est ni
journalisée, ni placée dans une représentation, y compris sous une forme
Basic. La base est l'API publique. Un suivi déjà connu reste un suivi ;
sinon la création envoie l'adresse publique du dépôt.
"""

from __future__ import annotations

import base64
import json
import os
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable, Mapping
from typing import Any

from brain_core.harnais.errors import HarnessRefusedError
from brain_core.harnais.port import HarnessResult, Runtime, RuntimeStatus, Task


_PUBLIC_API = "https://api.cursor.com"
_PUBLIC_REPOSITORY = "https://github.com/"
_CREATION_MODEL = "grok-4.7"
_KEY_NAME = "CURSOR_API_KEY"
_OPAQUE_MARKS = ("://", "@", "\\", " ", "\t", "\n")


class CursorTransport:
    """Envoie start, query et cancel. L'ouvreur injecté évite toute connexion."""

    def __init__(
        self,
        *,
        repository: str,
        suivi: str | None = None,
        opener: Callable[[urllib.request.Request], Any] | None = None,
        environ: Mapping[str, str] | None = None,
    ) -> None:
        if not isinstance(repository, str) or repository != repository.strip() or not repository:
            raise HarnessRefusedError()
        if repository.startswith("/") or any(mark in repository for mark in _OPAQUE_MARKS):
            raise HarnessRefusedError()
        if suivi is not None:
            _require_opaque(suivi)
        if opener is not None and not callable(opener):
            raise HarnessRefusedError()
        self._repository = repository
        self._suivi = suivi
        self._opener = opener
        self._environ = environ

    def __repr__(self) -> str:
        return (
            f"CursorTransport(repository={self._repository!r}, suivi={self._suivi!r})"
        )

    def start(self, task: Task, authorization: object) -> Runtime:
        del authorization
        if not isinstance(task, Task):
            raise HarnessRefusedError()
        text = _passage_text(task)
        if self._suivi is not None:
            self._json(
                "POST",
                f"/v0/agents/{self._suivi}/followup",
                {"prompt": {"text": text}},
            )
            return Runtime(runtime_id=self._suivi, harness_id=task.harness_id)
        payload = self._json(
            "POST",
            "/v0/agents",
            {
                "prompt": {"text": text},
                "source": {"repository": _public_repository(self._repository)},
                "model": _CREATION_MODEL,
            },
        )
        runtime_id = payload.get("id")
        if not isinstance(runtime_id, str):
            raise HarnessRefusedError()
        return Runtime(runtime_id=runtime_id, harness_id=task.harness_id)

    def query(self, runtime: Runtime) -> HarnessResult:
        if not isinstance(runtime, Runtime):
            raise HarnessRefusedError()
        payload = self._json("GET", f"/v0/agents/{runtime.runtime_id}", None)
        return HarnessResult(
            runtime_id=runtime.runtime_id,
            status=_runtime_status(payload.get("status")),
        )

    def cancel(self, runtime: Runtime) -> HarnessResult:
        if not isinstance(runtime, Runtime):
            raise HarnessRefusedError()
        self._exchange("POST", f"/v0/agents/{runtime.runtime_id}/stop", {})
        return HarnessResult(
            runtime_id=runtime.runtime_id,
            status=RuntimeStatus.CANCELLED,
        )

    def _json(self, method: str, path: str, payload: Mapping[str, Any] | None) -> dict[str, Any]:
        raw = self._exchange(method, path, payload)
        if not raw:
            return {}
        try:
            parsed = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            raise HarnessRefusedError() from None
        if not isinstance(parsed, dict):
            raise HarnessRefusedError()
        return parsed

    def _exchange(
        self,
        method: str,
        path: str,
        payload: Mapping[str, Any] | None,
    ) -> bytes:
        key = _key_at_call(self._environ)
        coded = base64.b64encode(f"{key}:".encode("utf-8")).decode("ascii")
        data = None if payload is None else json.dumps(payload).encode("utf-8")
        headers = {
            "Accept": "application/json",
            "Authorization": f"Basic {coded}",
        }
        if data is not None:
            headers["Content-Type"] = "application/json"
        http_request = urllib.request.Request(
            join(_PUBLIC_API, path),
            data=data,
            headers=headers,
            method=method,
        )
        send = urllib.request.urlopen if self._opener is None else self._opener
        response: Any = None
        try:
            response = send(http_request)
            return _as_bytes(response.read())
        except urllib.error.HTTPError as exc:
            exc.close()
            raise HarnessRefusedError() from None
        except HarnessRefusedError:
            raise
        except Exception:
            raise HarnessRefusedError() from None
        finally:
            closer = getattr(response, "close", None)
            if callable(closer):
                closer()


def join(base: str, path: str) -> str:
    """Joint la base publique et le chemin du port."""
    left = base if base.endswith("/") else f"{base}/"
    right = path[1:] if path.startswith("/") else path
    return urllib.parse.urljoin(left, right)


def _key_at_call(environ: Mapping[str, str] | None) -> str:
    env = os.environ if environ is None else environ
    value = env.get(_KEY_NAME, "")
    if not isinstance(value, str) or not value.strip():
        raise HarnessRefusedError()
    return value.strip()


def _passage_text(task: Task) -> str:
    chunks = [part.strip() for part in (task.title, task.body) if part.strip()]
    if not chunks:
        raise HarnessRefusedError()
    return "\n\n".join(chunks)


def _runtime_status(value: object) -> RuntimeStatus:
    if not isinstance(value, str):
        raise HarnessRefusedError()
    name = value.strip().upper()
    if name == "FINISHED":
        return RuntimeStatus.SUCCEEDED
    if name in {"FAILED", "ERROR"}:
        return RuntimeStatus.FAILED
    # Le port n'a pas d'état intermédiaire : un passage non terminé n'est pas un succès.
    if name in {"CANCELLED", "CANCELED", "STOPPED", "CREATING", "RUNNING"}:
        return RuntimeStatus.CANCELLED
    raise HarnessRefusedError()


def _public_repository(reference: str) -> str:
    """Adresse publique d'une référence propriétaire/nom, ou un refus sans appel."""
    if (
        not isinstance(reference, str)
        or not reference
        or reference != reference.strip()
        or reference.startswith("/")
        or any(mark in reference for mark in _OPAQUE_MARKS)
    ):
        raise HarnessRefusedError()
    owner, slash, name = reference.partition("/")
    if slash != "/" or "/" in name or not owner or not name:
        raise HarnessRefusedError()
    return f"{_PUBLIC_REPOSITORY}{reference}"


def _require_opaque(value: str) -> None:
    if not isinstance(value, str) or not value.strip() or value != value.strip():
        raise HarnessRefusedError()
    if value.startswith("/") or any(mark in value for mark in _OPAQUE_MARKS):
        raise HarnessRefusedError()


def _as_bytes(raw: object) -> bytes:
    if isinstance(raw, bytes):
        return raw
    if isinstance(raw, str):
        return raw.encode("utf-8")
    if isinstance(raw, bytearray | memoryview):
        return bytes(raw)
    raise HarnessRefusedError()
