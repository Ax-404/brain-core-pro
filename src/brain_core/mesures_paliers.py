"""L4 — mesures déterministes et proposition de palier.

Lit des payloads ``cycle_journal`` (JSONB / lignes JSON). Propose un palier.
N'écrit jamais un palier d'autonomie ni le fichier de politique d'autonomie.
Les seuils versionnés sont des candidates tant que ``statut`` n'est pas
``approuves``.
"""

from __future__ import annotations

import hashlib
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from brain_core.autonomy.levels import AutonomyLevel, level_rank

SEUILS_REL = "docs/seuils-paliers-l4.yml"
_SEUILS_PATH = Path(__file__).resolve().parents[2] / SEUILS_REL
_STATUT_APPROUVES = "approuves"
_STATUT_PROPOSES = "proposes_non_approuves"
_DONNEES = frozenset({"complete", "partielle", "insuffisante"})
_TS = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")
_EVENT_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.:-]{0,79}$")
_LEVELS = tuple(level.value for level in AutonomyLevel)


@dataclass(frozen=True)
class SeuilsPalier:
    """Seuils de proposition. ``approuves`` faux tant que non validés par Axel."""

    statut: str
    missions_min: int | None
    temps_axel_median_max_s: int | None
    retours_arriere_max: int | None
    source: str
    empreinte: str

    @property
    def approuves(self) -> bool:
        return self.statut == _STATUT_APPROUVES


@dataclass(frozen=True)
class RapportPalier:
    """Proposition seulement. Aucune application de palier."""

    fenetre: str
    missions_observees: int
    temps_axel_total_s: int | None
    temps_axel_median_s: int | None
    retours_arriere: Mapping[str, int]
    donnees: str
    palier_actuel: str
    palier_propose: str
    motif: tuple[str, ...]
    seuils_ref: str

    def __post_init__(self) -> None:
        if self.donnees not in _DONNEES:
            raise ValueError("donnees invalide")
        if self.palier_actuel not in _LEVELS or self.palier_propose not in _LEVELS:
            raise ValueError("palier invalide")
        if self.donnees != "complete" and self.palier_propose != self.palier_actuel:
            raise ValueError("données incomplètes : palier_propose doit égaler palier_actuel")


def load_seuils(text: str | None = None, *, path: Path | None = None) -> SeuilsPalier:
    """Charge les seuils versionnés. Défaut : fichier gouvernance du dépôt."""
    if text is not None:
        raw = text
        source = "inline"
    else:
        target = path if path is not None else _SEUILS_PATH
        raw = target.read_text(encoding="utf-8")
        source = SEUILS_REL if target == _SEUILS_PATH else str(target)
    statut, missions_min, median_max, retours_max = _parse_seuils(raw)
    digest = hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]
    return SeuilsPalier(
        statut=statut,
        missions_min=missions_min,
        temps_axel_median_max_s=median_max,
        retours_arriere_max=retours_max,
        source=source,
        empreinte=digest,
    )


def propose_palier(
    payloads: Sequence[Mapping[str, object]],
    *,
    palier_actuel: str | AutonomyLevel,
    seuils: SeuilsPalier,
) -> RapportPalier:
    """Mesure et propose. Fonction pure : pas d'horloge, pas d'écriture."""
    current = _level(palier_actuel)
    motifs: list[str] = []
    starts, ends, retours, ignored, bad_clock, collect_order = _collect(payloads)

    if ignored:
        motifs.append("payload_ignore")
    if bad_clock:
        motifs.append("bad_clock")

    durations, open_starts, orphan_ends, pair_order = _pair(starts, ends)
    out_of_order = collect_order + pair_order
    if out_of_order:
        motifs.append("out_of_order")
    if open_starts:
        motifs.append("axel_ouvert")
    if orphan_ends:
        motifs.append("axel_fin_sans_debut")

    mission_keys = sorted(set(starts) | set(ends) | {mission for mission, _kind in retours})
    total = sum(durations) if durations else None
    median = _median(durations) if durations else None
    counts = _retour_counts(retours)
    fenetre = _fenetre(payloads, starts, ends)

    donnees = _donnees(
        durations=durations,
        open_starts=open_starts,
        orphan_ends=orphan_ends,
        bad_clock=bad_clock,
        out_of_order=out_of_order,
        ignored=ignored,
        has_axel=bool(starts or ends),
        has_any=bool(starts or ends or retours),
    )
    if donnees != "complete":
        motifs.append(f"donnees_{donnees}")

    propose = current
    if not seuils.approuves:
        motifs.append("seuils_non_approuves")
    elif donnees != "complete":
        pass
    elif not _seuils_complets(seuils):
        motifs.append("seuils_incomplets")
    else:
        propose, rise_motifs = _proposer(current, len(mission_keys), median, counts, seuils)
        motifs.extend(rise_motifs)

    if donnees != "complete":
        propose = current

    unique_motifs = tuple(dict.fromkeys(motifs))
    return RapportPalier(
        fenetre=fenetre,
        missions_observees=len(mission_keys),
        temps_axel_total_s=total,
        temps_axel_median_s=median,
        retours_arriere=counts,
        donnees=donnees,
        palier_actuel=current,
        palier_propose=propose,
        motif=unique_motifs or ("mesure",),
        seuils_ref=f"{seuils.source}#{seuils.empreinte}",
    )


def format_rapport(rapport: RapportPalier) -> str:
    """Format texte du cadre L4."""
    retours = (
        "{ revert: "
        f"{rapport.retours_arriere.get('revert', 0)}, "
        "rollback: "
        f"{rapport.retours_arriere.get('rollback', 0)}, "
        "reopen: "
        f"{rapport.retours_arriere.get('reopen', 0)} }}"
    )
    total = "null" if rapport.temps_axel_total_s is None else str(rapport.temps_axel_total_s)
    median = "null" if rapport.temps_axel_median_s is None else str(rapport.temps_axel_median_s)
    motifs = ",".join(rapport.motif)
    return (
        f"fenetre: {rapport.fenetre}\n"
        f"missions_observees: {rapport.missions_observees}\n"
        f"temps_axel_total_s: {total}\n"
        f"temps_axel_median_s: {median}\n"
        f"retours_arriere: {retours}\n"
        f"donnees: {rapport.donnees}\n"
        f"palier_actuel: {rapport.palier_actuel}\n"
        f"palier_propose: {rapport.palier_propose}\n"
        f"motif: {motifs}\n"
        f"seuils_ref: {rapport.seuils_ref}\n"
    )


def _parse_seuils(text: str) -> tuple[str, int | None, int | None, int | None]:
    if not isinstance(text, str) or not text.strip():
        raise ValueError("seuils illisibles")
    found: dict[str, str] = {}
    for raw in text.splitlines():
        line = raw.split("#", 1)[0].strip()
        if not line or ":" not in line:
            continue
        key, _, value = line.partition(":")
        name = key.strip()
        if name in found:
            raise ValueError(f"seuil dupliqué: {name}")
        found[name] = value.strip()
    statut = found.get("statut", _STATUT_PROPOSES)
    if statut not in {_STATUT_APPROUVES, _STATUT_PROPOSES}:
        raise ValueError("statut de seuils inconnu")
    return (
        statut,
        _optional_int(found.get("missions_min")),
        _optional_int(found.get("temps_axel_median_max_s")),
        _optional_int(found.get("retours_arriere_max")),
    )


def _optional_int(raw: str | None) -> int | None:
    if raw is None or raw == "" or raw == "null":
        return None
    if not raw.isdigit():
        raise ValueError("seuil numérique invalide")
    return int(raw)


def _level(value: str | AutonomyLevel) -> str:
    if isinstance(value, AutonomyLevel):
        return value.value
    if value not in _LEVELS:
        raise ValueError("palier invalide")
    return value


def _collect(
    payloads: Sequence[Mapping[str, object]],
) -> tuple[
    dict[str, list[tuple[str, str]]],
    dict[str, list[tuple[str, str]]],
    list[tuple[str, str]],
    int,
    int,
    int,
]:
    """Déduplique par ``event`` (idempotence). Trie ensuite par ts."""
    seen_ids: set[str] = set()
    starts: dict[str, list[tuple[str, str]]] = {}
    ends: dict[str, list[tuple[str, str]]] = {}
    retours: list[tuple[str, str, str]] = []
    ignored = 0
    bad_clock = 0
    out_of_order = 0

    for raw in payloads:
        if not isinstance(raw, Mapping):
            ignored += 1
            continue
        kind = raw.get("kind")
        ts_raw = raw.get("ts")
        if not isinstance(ts_raw, str) or _TS.fullmatch(ts_raw) is None:
            if kind in {"axel", "retour"}:
                bad_clock += 1
            else:
                ignored += 1
            continue
        event = raw.get("event")
        if isinstance(event, str) and _EVENT_ID.fullmatch(event) is not None:
            if event in seen_ids:
                continue
            seen_ids.add(event)
        mission = _mission_key(raw)
        if kind == "axel":
            decision = raw.get("decision")
            if decision not in {"start", "end"} or mission is None:
                ignored += 1
                continue
            bucket = starts if decision == "start" else ends
            bucket.setdefault(mission, []).append((ts_raw, event if isinstance(event, str) else ""))
        elif kind == "retour":
            decision = raw.get("decision")
            if decision not in {"revert", "rollback", "reopen"} or mission is None:
                ignored += 1
                continue
            retours.append((mission, decision, ts_raw))
        else:
            continue

    for mission, rows in list(starts.items()):
        starts[mission] = sorted(rows, key=lambda item: item[0])
    for mission, rows in list(ends.items()):
        ends[mission] = sorted(rows, key=lambda item: item[0])

    for mission, start_rows in starts.items():
        end_rows = ends.get(mission, [])
        if start_rows and end_rows and end_rows[0][0] < start_rows[0][0]:
            out_of_order += 1

    retour_pairs = [(mission, decision) for mission, decision, _ts in retours]
    return starts, ends, retour_pairs, ignored, bad_clock, out_of_order


def _mission_key(payload: Mapping[str, object]) -> str | None:
    mission = payload.get("mission")
    if isinstance(mission, str) and mission.strip() and "://" not in mission and "@" not in mission:
        token = mission.strip()
        if " " not in token:
            return f"m:{token}"
    issue = payload.get("issue")
    if type(issue) is int and issue > 0:
        return f"i:{issue}"
    return None


def _pair(
    starts: Mapping[str, list[tuple[str, str]]],
    ends: Mapping[str, list[tuple[str, str]]],
) -> tuple[list[int], int, int, int]:
    durations: list[int] = []
    open_starts = 0
    orphan_ends = 0
    out_of_order = 0
    for mission in sorted(set(starts) | set(ends)):
        start_q = list(starts.get(mission, ()))
        end_q = list(ends.get(mission, ()))
        while start_q and end_q:
            ts_start, _ = start_q.pop(0)
            ts_end, _ = end_q.pop(0)
            delta = _seconds(ts_start, ts_end)
            if delta is None or delta < 0:
                out_of_order += 1
                continue
            durations.append(delta)
        open_starts += len(start_q)
        orphan_ends += len(end_q)
    return durations, open_starts, orphan_ends, out_of_order


def _seconds(start: str, end: str) -> int | None:
    try:
        a = datetime.strptime(start, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
        b = datetime.strptime(end, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
    except ValueError:
        return None
    return int((b - a).total_seconds())


def _median(values: list[int]) -> int:
    ordered = sorted(values)
    mid = len(ordered) // 2
    if len(ordered) % 2 == 1:
        return ordered[mid]
    return (ordered[mid - 1] + ordered[mid]) // 2


def _retour_counts(retours: list[tuple[str, str]]) -> dict[str, int]:
    counts = {"revert": 0, "rollback": 0, "reopen": 0}
    for _mission, kind in retours:
        if kind in counts:
            counts[kind] += 1
    return counts


def _fenetre(
    payloads: Sequence[Mapping[str, object]],
    starts: Mapping[str, list[tuple[str, str]]],
    ends: Mapping[str, list[tuple[str, str]]],
) -> str:
    stamps: list[str] = []
    for rows in starts.values():
        stamps.extend(ts for ts, _ in rows)
    for rows in ends.values():
        stamps.extend(ts for ts, _ in rows)
    for raw in payloads:
        if isinstance(raw, Mapping) and raw.get("kind") == "retour":
            ts = raw.get("ts")
            if isinstance(ts, str) and _TS.fullmatch(ts):
                stamps.append(ts)
    if not stamps:
        return "null .. null"
    return f"{min(stamps)} .. {max(stamps)}"


def _donnees(
    *,
    durations: list[int],
    open_starts: int,
    orphan_ends: int,
    bad_clock: int,
    out_of_order: int,
    ignored: int,
    has_axel: bool,
    has_any: bool,
) -> str:
    if not has_any:
        return "insuffisante"
    if bad_clock or out_of_order or open_starts or orphan_ends or ignored:
        if durations or has_axel:
            return "partielle"
        return "insuffisante"
    if not durations:
        # retours seuls, sans paire Axel : partielle (pas de temps Axel)
        return "partielle"
    return "complete"


def _seuils_complets(seuils: SeuilsPalier) -> bool:
    return (
        seuils.missions_min is not None
        and seuils.temps_axel_median_max_s is not None
        and seuils.retours_arriere_max is not None
    )


def _proposer(
    current: str,
    missions: int,
    median: int | None,
    counts: Mapping[str, int],
    seuils: SeuilsPalier,
) -> tuple[str, list[str]]:
    missions_min = seuils.missions_min
    median_max = seuils.temps_axel_median_max_s
    retours_max = seuils.retours_arriere_max
    if missions_min is None or median_max is None or retours_max is None:
        raise AssertionError("seuils incomplets pour proposer")
    total_retours = sum(counts.values())
    motifs: list[str] = []
    if (
        median is not None
        and missions >= missions_min
        and median <= median_max
        and total_retours <= retours_max
    ):
        nxt = _next_level(current)
        if nxt is None:
            motifs.append("deja_max")
            return current, motifs
        motifs.append("seuils_atteints")
        return nxt, motifs
    motifs.append("seuils_non_atteints")
    return current, motifs


def _next_level(current: str) -> str | None:
    rank = level_rank(AutonomyLevel(current))
    for level in AutonomyLevel:
        if level_rank(level) == rank + 1:
            return level.value
    return None
