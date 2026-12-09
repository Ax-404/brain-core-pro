"""Harnais de rejeu déterministe de payloads ``cycle_journal``.

Distinct de ``brain_core.harnais`` (exécution de mission). Pas de CLI :
exécution via pytest. Pas d'horloge système, pas de forge, pas de base.
Codes d'écart : vocabulaire ``recette``.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

from brain_core.mesures_paliers import SeuilsPalier, propose_palier

_CODE = re.compile(r"^[a-z][a-z0-9_-]{0,31}$")
_NOM = re.compile(r"^[a-z][a-z0-9-]{0,40}$")
_CASE_ID = re.compile(r"^[a-z][a-z0-9_-]{0,40}$")
_TS = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")
_REPO = re.compile(r"^[A-Za-z0-9._/-]+$")
_EVENT = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.:-]{0,79}$")
_CYCLE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$")

_ORACLE = frozenset({"issue", "summary", "axel", "retour"})
_UNKNOWN = frozenset({"status", "environment", "event"})
_ISSUE_DECISIONS = frozenset({"launch", "refuse", "wait"})
_AXEL_DECISIONS = frozenset({"start", "end"})
_RETOUR_DECISIONS = frozenset({"revert", "rollback", "reopen"})

_FORBIDDEN = frozenset(
    {
        "title",
        "body",
        "comment",
        "token",
        "dsn",
        "host",
        "hostname",
        "ip",
        "url",
        "secret",
        "password",
        "passwd",
        "message",
        "contenu",
        "jeton",
        "authorization",
        "private_key",
    }
)

_COMMON = frozenset({"kind", "ts", "repository"})
_KEYS = {
    "issue": _COMMON
    | frozenset({"cycle", "issue", "decision", "reason", "launches_today", "next_launch_at"}),
    "summary": _COMMON | frozenset({"cycle", "seen", "launched", "refused", "waiting", "halt_cause"}),
    "axel": _COMMON | frozenset({"decision", "reason", "event", "issue", "mission"}),
    "retour": _COMMON | frozenset({"decision", "reason", "event", "issue", "mission", "pull", "sha"}),
}


@dataclass(frozen=True)
class Cas:
    """Un cas de scénario : identifiant et code attendu."""

    id: str
    attendu: str


@dataclass(frozen=True)
class Scenario:
    """Scénario JSON aligné recette : ``nom`` et ``cas``."""

    nom: str
    cas: tuple[Cas, ...]


@dataclass(frozen=True)
class Verdict:
    """Verdict déterministe sans secret."""

    scenario: str
    empreinte: str
    ecarts: tuple[str, ...]
    observations: tuple[tuple[str, str], ...]


@dataclass(frozen=True)
class _State:
    decisions: Mapping[int, str]
    unknown: bool
    contrat: tuple[str, ...]
    palier_ok: bool | None


def load_scenario(source: Mapping[str, object] | str | Path) -> Scenario | None:
    """Charge un scénario JSON (forme ``nom`` + ``cas``). ``None`` si illisible."""
    payload = _mapping(source)
    if payload is None:
        return None
    if not _version_ok(payload.get("version"), "version" in payload):
        return None
    nom = payload.get("nom")
    if not isinstance(nom, str) or _NOM.fullmatch(nom) is None:
        return None
    cas = _cases(payload.get("cas"))
    if cas is None:
        return None
    return Scenario(nom, cas)


def load_payloads(source: Sequence[object] | str | Path) -> tuple[Mapping[str, object], ...] | None:
    """Charge une liste de payloads JSON. ``None`` si illisible."""
    raw = _sequence(source)
    if raw is None:
        return None
    rows: list[Mapping[str, object]] = []
    for item in raw:
        if not isinstance(item, Mapping):
            return None
        rows.append(dict(item))
    return tuple(rows)


def rejeu_cycle_journal(
    payloads: Sequence[Mapping[str, object]],
    scenario: Scenario,
    *,
    seuils: SeuilsPalier | None = None,
    palier_actuel: str = "A0",
) -> Verdict:
    """Rejoue des payloads contre un scénario. Fonction pure."""
    state = _scan(payloads, seuils, palier_actuel)
    observations = _observations(scenario, state)
    ecarts = list(state.contrat)
    if state.unknown:
        ecarts.append("illisible")
    for case_id, observed in observations:
        expected = _attendu(scenario, case_id)
        if expected is not None and observed != expected:
            ecarts.append(case_id)
    ordered = tuple(_unique(ecarts))
    return Verdict(
        scenario=scenario.nom,
        empreinte=_empreinte(payloads, scenario),
        ecarts=ordered,
        observations=observations,
    )


def exit_code(verdict: Verdict) -> int:
    """0 si aucun écart, 1 sinon."""
    return 0 if not verdict.ecarts else 1


def _scan(
    payloads: Sequence[Mapping[str, object]],
    seuils: SeuilsPalier | None,
    palier_actuel: str,
) -> _State:
    decisions: dict[int, str] = {}
    contrat: list[str] = []
    unknown = False
    for raw in payloads:
        kind = raw.get("kind")
        if not isinstance(kind, str):
            contrat.append("refus")
            continue
        if _FORBIDDEN & set(raw):
            contrat.append("refus")
            continue
        ts = raw.get("ts")
        if not isinstance(ts, str) or _TS.fullmatch(ts) is None:
            contrat.append("refus")
            continue
        if kind in _UNKNOWN:
            unknown = True
            continue
        if kind not in _ORACLE:
            unknown = True
            continue
        allowed = _KEYS[kind]
        if set(raw) - allowed:
            contrat.append("refus")
            continue
        if not _repo_ok(raw.get("repository")):
            contrat.append("refus")
            continue
        if kind == "issue":
            _take_issue(raw, decisions, contrat)
        elif kind == "summary":
            _take_summary(raw, contrat)
        elif kind == "axel":
            _take_axel(raw, contrat)
        else:
            _take_retour(raw, contrat)
    palier_ok = _palier(payloads, seuils, palier_actuel)
    return _State(decisions, unknown, tuple(_unique(contrat)), palier_ok)


def _take_issue(raw: Mapping[str, object], decisions: dict[int, str], contrat: list[str]) -> None:
    if not _cycle_ok(raw.get("cycle")):
        contrat.append("refus")
        return
    issue = raw.get("issue")
    decision = raw.get("decision")
    reason = raw.get("reason")
    if type(issue) is not int or issue < 1:
        contrat.append("refus")
        return
    if decision not in _ISSUE_DECISIONS or not isinstance(reason, str) or _CODE.fullmatch(reason) is None:
        contrat.append("refus")
        return
    launches = raw.get("launches_today")
    if launches is not None and (type(launches) is not int or launches < 0):
        contrat.append("refus")
        return
    nxt = raw.get("next_launch_at")
    if nxt is not None and (not isinstance(nxt, str) or _TS.fullmatch(nxt) is None):
        contrat.append("refus")
        return
    decisions[issue] = decision


def _take_summary(raw: Mapping[str, object], contrat: list[str]) -> None:
    if not _cycle_ok(raw.get("cycle")):
        contrat.append("refus")
        return
    for key in ("seen", "launched", "refused", "waiting"):
        value = raw.get(key)
        if type(value) is not int or value < 0:
            contrat.append("refus")
            return
    halt = raw.get("halt_cause")
    if halt is not None and (not isinstance(halt, str) or _CODE.fullmatch(halt) is None):
        contrat.append("refus")


def _take_axel(raw: Mapping[str, object], contrat: list[str]) -> None:
    if raw.get("decision") not in _AXEL_DECISIONS:
        contrat.append("refus")
        return
    if not _measure_ref(raw):
        contrat.append("refus")


def _take_retour(raw: Mapping[str, object], contrat: list[str]) -> None:
    if raw.get("decision") not in _RETOUR_DECISIONS:
        contrat.append("refus")
        return
    if not _measure_ref(raw):
        contrat.append("refus")
        return
    pull = raw.get("pull")
    if pull is not None and (type(pull) is not int or pull < 1):
        contrat.append("refus")
        return
    sha = raw.get("sha")
    if sha is not None and (not isinstance(sha, str) or len(sha) != 40):
        contrat.append("refus")


def _measure_ref(raw: Mapping[str, object]) -> bool:
    reason = raw.get("reason")
    event = raw.get("event")
    if not isinstance(reason, str) or _CODE.fullmatch(reason) is None:
        return False
    if not isinstance(event, str) or _EVENT.fullmatch(event) is None:
        return False
    issue = raw.get("issue")
    mission = raw.get("mission")
    has_issue = type(issue) is int and issue > 0
    has_mission = isinstance(mission, str) and bool(mission.strip()) and "://" not in mission
    return has_issue or has_mission


def _palier(
    payloads: Sequence[Mapping[str, object]],
    seuils: SeuilsPalier | None,
    palier_actuel: str,
) -> bool | None:
    if seuils is None:
        return None
    rapport = propose_palier(payloads, palier_actuel=palier_actuel, seuils=seuils)
    return rapport.palier_propose == rapport.palier_actuel


def _observations(scenario: Scenario, state: _State) -> tuple[tuple[str, str], ...]:
    rows: list[tuple[str, str]] = []
    for case in scenario.cas:
        rows.append((case.id, _observed(case.id, state)))
    return tuple(rows)


def _observed(case_id: str, state: _State) -> str:
    if case_id == "contrat":
        return "ok" if not state.contrat else "refus"
    if case_id == "kind-inconnu":
        return "illisible" if state.unknown else "ok"
    if case_id == "palier":
        if state.palier_ok is None:
            return "indetermine"
        return "ok" if state.palier_ok else "refus"
    if case_id.startswith("issue-"):
        number = _issue_id(case_id)
        if number is None:
            return "indetermine"
        return state.decisions.get(number, "indetermine")
    return "indetermine"


def _issue_id(case_id: str) -> int | None:
    suffix = case_id.removeprefix("issue-")
    if not suffix.isdecimal():
        return None
    number = int(suffix)
    return number if number > 0 else None


def _attendu(scenario: Scenario, case_id: str) -> str | None:
    for case in scenario.cas:
        if case.id == case_id:
            return case.attendu
    return None


def _empreinte(payloads: Sequence[Mapping[str, object]], scenario: Scenario) -> str:
    body = {
        "payloads": list(payloads),
        "scenario": {
            "nom": scenario.nom,
            "cas": [{"id": case.id, "attendu": case.attendu} for case in scenario.cas],
        },
    }
    raw = json.dumps(body, ensure_ascii=True, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _cases(value: object) -> tuple[Cas, ...] | None:
    if not isinstance(value, list) or not value:
        return None
    rows: list[Cas] = []
    seen: set[str] = set()
    for item in value:
        if not isinstance(item, dict):
            return None
        case_id = item.get("id")
        expected = item.get("attendu")
        if not isinstance(case_id, str) or _CASE_ID.fullmatch(case_id) is None:
            return None
        if not isinstance(expected, str) or _CODE.fullmatch(expected) is None:
            return None
        if case_id in seen:
            return None
        seen.add(case_id)
        rows.append(Cas(case_id, expected))
    return tuple(rows)


def _version_ok(value: object, present: bool) -> bool:
    if not present:
        return True
    return value == 1


def _repo_ok(value: object) -> bool:
    return isinstance(value, str) and bool(value) and _REPO.fullmatch(value) is not None and "://" not in value


def _cycle_ok(value: object) -> bool:
    return isinstance(value, str) and _CYCLE.fullmatch(value) is not None


def _unique(items: Sequence[str]) -> list[str]:
    seen: set[str] = set()
    out: list[str] = []
    for item in items:
        if item in seen:
            continue
        seen.add(item)
        out.append(item)
    return out


def _mapping(source: Mapping[str, object] | str | Path) -> dict[str, object] | None:
    if isinstance(source, Mapping):
        return dict(source)
    text = _read_text(source)
    if text is None:
        return None
    try:
        payload = json.loads(text)
    except json.JSONDecodeError:
        return None
    if not isinstance(payload, dict):
        return None
    return payload


def _sequence(source: Sequence[object] | str | Path) -> list[object] | None:
    if isinstance(source, (str, Path)):
        text = _read_text(source)
        if text is None:
            return None
        try:
            payload = json.loads(text)
        except json.JSONDecodeError:
            return None
        if not isinstance(payload, list):
            return None
        return list(payload)
    return list(source)


def _read_text(source: str | Path) -> str | None:
    try:
        return Path(source).read_text(encoding="utf-8")
    except OSError:
        return None
