"""Transports dont le client est injecté.

Quatre identifiants partagent une classe. Sans client, start, query
et cancel refusent avant tout appel. Avec un client, ils délèguent.
"""

from __future__ import annotations

from brain_core.harnais.errors import HarnessRefusedError
from brain_core.harnais.port import HarnessResult, Runtime, Task


IDENTIFIANTS_INJECTES = frozenset(
    {
        "antigravity",
        "claude-code",
        "opencode",
        "orca",
    }
)
_MOTIF = "configuration_absente"
_MESSAGE = "Le transport n'est pas configuré."


class TransportInjecte:
    """start, query et cancel. Le client éventuel est déjà construit."""

    def __init__(self, harness_id: str, client: object | None = None) -> None:
        if harness_id not in IDENTIFIANTS_INJECTES:
            raise HarnessRefusedError()
        self.harness_id = harness_id
        self._client = client

    def __repr__(self) -> str:
        return f"TransportInjecte(harness_id={self.harness_id!r})"

    def start(self, task: Task, authorization: object) -> Runtime:
        client = self._client
        if client is None:
            raise _refus_configuration()
        return client.start(task, authorization)  # type: ignore[attr-defined]

    def query(self, runtime: Runtime) -> HarnessResult:
        client = self._client
        if client is None:
            raise _refus_configuration()
        return client.query(runtime)  # type: ignore[attr-defined]

    def cancel(self, runtime: Runtime) -> HarnessResult:
        client = self._client
        if client is None:
            raise _refus_configuration()
        return client.cancel(runtime)  # type: ignore[attr-defined]


def _refus_configuration() -> HarnessRefusedError:
    erreur = HarnessRefusedError()
    setattr(erreur, "motif", _MOTIF)
    erreur.args = (_MESSAGE,)
    return erreur
