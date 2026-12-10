"""Logins forge et rôles non humains partagés par le garde et les corrections."""

from __future__ import annotations

from collections.abc import Mapping

SERVICE_ACTOR = "brain-pro-dev-bot[bot]"
CODER_FORGE_LOGIN = "cursor-agent"
# Login GitHub prévu pour l'application Brainiac (non déployée — dépendance Infra).
BRAINIAC_GITHUB_APP_LOGIN = "brain-brainiac[bot]"
AGENT_GIT_CI_ACTOR = "Agent Git CI"

_NON_HUMAN_EXACT = frozenset(
    {
        SERVICE_ACTOR.casefold(),
        CODER_FORGE_LOGIN.casefold(),
        BRAINIAC_GITHUB_APP_LOGIN.casefold(),
    }
)

NON_HUMAN_FORGE_LOGINS: frozenset[str] = frozenset(
    {
        SERVICE_ACTOR,
        CODER_FORGE_LOGIN,
        BRAINIAC_GITHUB_APP_LOGIN,
    }
)


def is_non_human_forge_login(login: str) -> bool:
    """Vrai pour le service, les bots forge et les identités d'agent connues."""
    if not isinstance(login, str):
        return True
    folded = login.strip().casefold()
    if not folded:
        return True
    if folded.endswith("[bot]"):
        return True
    return folded in _NON_HUMAN_EXACT


def mission_go_actor_from_events(
    events: tuple[Mapping[str, object], ...],
    *,
    label: str,
) -> str | None:
    """Retourne l'acteur du dernier événement ``labeled`` pour ``label``."""
    found: str | None = None
    for event in events:
        if str(event.get("event")) != "labeled":
            continue
        payload = event.get("label")
        name = ""
        if isinstance(payload, Mapping) and isinstance(payload.get("name"), str):
            name = payload["name"]
        elif isinstance(payload, str):
            name = payload
        if name != label:
            continue
        actor = event.get("actor")
        login = ""
        if isinstance(actor, Mapping) and isinstance(actor.get("login"), str):
            login = actor["login"].strip()
        elif isinstance(actor, str):
            login = actor.strip()
        if login:
            found = login
    return found

