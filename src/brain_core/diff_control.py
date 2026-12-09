"""Contrôle du diff : tests d'acceptation verrouillés et zones sensibles.

L1 échoue si une pull request modifie, ajoute ou supprime un fichier sous
un chemin ``tests/acceptance/<mission>/`` déjà déclaré sur la base. La seule
exception est un chemin de la liste unique de gouvernance.

L2 classe les fichiers et les lignes de hunk. Une zone touchée produit le
résultat ``revue d'Axel requise``. Sinon, rien n'est demandé. La zone
gouvernance reprend la liste unique, elle n'est pas recopiée dans les motifs.

Une liste vide, illisible, ou qui ne couvre plus les chemins critiques
(``docs/gouvernance.yml``, ``.github/workflows/``) est traitée comme
gouvernance, comme ``qualify_demand`` pour ``liste_vide``.
"""

from __future__ import annotations

import fnmatch
import os
import re
import subprocess  # nosec B404 # liste fixe
import sys
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path

from brain_core.anti_slop import reference_refused, resolve_base
from brain_core.contracts.errors import InvalidContractError
from brain_core.contracts.mission import ACCEPTANCE_ROOT, acceptance_directory
from brain_core.gouvernance_liste import load_governance_paths, path_is_governance


REVIEW_MARK = "revue d'Axel requise"
QUIET_MARK = "rien n'est demandé"
HUNK_PREFIX = "hunk:"
ZONES_FILE = "docs/zones-diff.yml"
CRITICAL_GOVERNANCE_PROBES = (
    "docs/gouvernance.yml",
    ".github/workflows/ci.yml",
)
CONFIG_ZONES = (
    "argent",
    "donnees_perso",
    "secu_auth",
    "migrations",
    "publication_externe",
)
ZONE_LABELS = {
    "argent": "argent",
    "donnees_perso": "données perso",
    "secu_auth": "sécu/auth",
    "migrations": "migrations",
    "publication_externe": "publication externe",
    "gouvernance": "gouvernance",
}
ZONE_ORDER = tuple(ZONE_LABELS)
_REV = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_./-]*")
_MOTIFS = frozenset(
    {
        "référence refusée",
        "base absente du clone",
        "git a refusé la base du diff",
        "diff illisible",
        "mission illisible",
        "gouvernance illisible",
        "zones illisibles",
    }
)
_KINDS = {
    "A": "added",
    "M": "modified",
    "D": "deleted",
    "T": "modified",
}


@dataclass(frozen=True)
class Change:
    """Fichier touché par le diff, avec les lignes ajoutées ou retirées."""

    path: str
    kind: str
    lines: tuple[str, ...] = ()
    previous: str | None = None


@dataclass(frozen=True)
class LockReport:
    """Chemins verrouillés bloqués, et chemins couverts par la gouvernance."""

    blocked: tuple[str, ...]
    excepted: tuple[str, ...]


@dataclass(frozen=True)
class ZoneHit:
    """Une zone touchée par un fichier du diff."""

    zone: str
    path: str


@dataclass(frozen=True)
class ZoneReport:
    """Zones touchées. Vide : rien n'est demandé."""

    hits: tuple[ZoneHit, ...]


def declared_acceptance_paths(entries: Iterable[str]) -> tuple[str, ...] | None:
    """Répertoires ``tests/acceptance/<mission>/`` lus sur la base."""
    found: list[str] = []
    prefix = ACCEPTANCE_ROOT + "/"
    for raw in entries:
        path = _declared_one(raw, prefix)
        if path == "":
            continue
        if path is None:
            return None
        found.append(path)
    return tuple(found)


def governance_list_trusted(listed: tuple[str, ...] | None) -> bool:
    """Vrai si la liste couvre encore les chemins critiques de gouvernance.

    Aligné sur ``qualify_demand`` : une liste absente ou vide n'est pas
    fiable. Une liste qui retire ``docs/gouvernance.yml`` ou le flux CI
    non plus.
    """
    if listed is None or not listed:
        return False
    return all(path_is_governance(probe, listed) for probe in CRITICAL_GOVERNANCE_PROBES)


def lock_report(
    changes: tuple[Change, ...],
    declared: tuple[str, ...],
    governance: tuple[str, ...] | None,
) -> LockReport | None:
    """Bloque tout diff sur un chemin déclaré, sauf chemin de gouvernance."""
    if governance is None:
        return None
    effective = governance if governance_list_trusted(governance) else ()
    blocked: list[str] = []
    excepted: list[str] = []
    for change in changes:
        _collect_lock(change, declared, effective, blocked, excepted)
    blocked_set = set(blocked)
    return LockReport(
        tuple(sorted(blocked_set)),
        tuple(sorted(set(excepted) - blocked_set)),
    )


def load_zone_motifs(text: str) -> dict[str, tuple[str, ...]] | None:
    """Cinq zones de motifs. La zone gouvernance dans le fichier est refusée."""
    parsed = _parse_zones(text)
    if parsed is None or set(parsed) != set(CONFIG_ZONES):
        return None
    if any(not items for items in parsed.values()):
        return None
    if any(not _motif_ok(item) for items in parsed.values() for item in items):
        return None
    return parsed


def zone_report(
    changes: tuple[Change, ...],
    motifs: Mapping[str, tuple[str, ...]],
    governance: tuple[str, ...] | None,
) -> ZoneReport | None:
    """Classe les fichiers et les lignes de hunk. La gouvernance vient de la liste.

    Liste vide, illisible ou sans couverture critique : chaque fichier
    touché est classé gouvernance, comme ``liste_vide`` dans
    ``qualify_demand``.
    """
    if set(motifs) != set(CONFIG_ZONES):
        return None
    trusted = governance_list_trusted(governance)
    listed = governance if isinstance(governance, tuple) and trusted else ()
    found: set[ZoneHit] = set()
    for change in changes:
        found.update(_hits_for(change, motifs, listed))
        if not trusted:
            for path in touched_paths(change):
                found.add(ZoneHit("gouvernance", path))
    ordered = tuple(sorted(found, key=_hit_key))
    return ZoneReport(ordered)


def render_lock(report: LockReport) -> str:
    """Texte du contrôle L1."""
    if report.blocked:
        return "tests verrouillés modifiés\n" + "\n".join(report.blocked) + "\n"
    lines = ["tests verrouillés intacts"]
    if report.excepted:
        lines.append("exception")
        lines.extend(report.excepted)
    return "\n".join(lines) + "\n"


def render_zones(report: ZoneReport) -> str:
    """Texte du contrôle L2. Sans zone, rien n'est demandé."""
    if not report.hits:
        return QUIET_MARK + "\n"
    lines = [REVIEW_MARK]
    current = ""
    for hit in report.hits:
        label = ZONE_LABELS[hit.zone]
        if label != current:
            lines.append(label)
            current = label
        lines.append("  " + hit.path)
    return "\n".join(lines) + "\n"


def assemble(name_status: str, unified: str) -> tuple[Change, ...] | None:
    """Réunit le statut des fichiers et les lignes de hunk."""
    rows = parse_name_status(name_status)
    hunks = parse_hunk_lines(unified)
    if rows is None or hunks is None:
        return None
    changes: list[Change] = []
    seen: set[str] = set()
    for kind, path, previous in rows:
        seen.add(path)
        if previous is not None:
            seen.add(previous)
        changes.append(Change(path, kind, _hunk_lines(hunks, path, previous), previous))
    for path, lines in hunks.items():
        if path not in seen:
            changes.append(Change(path, "modified", lines, None))
    return tuple(changes)


def parse_name_status(text: str) -> tuple[tuple[str, str, str | None], ...] | None:
    """Lignes ``git diff --name-status`` : kind, chemin, ancien chemin."""
    if not isinstance(text, str):
        return None
    rows: list[tuple[str, str, str | None]] = []
    for raw in text.splitlines():
        if raw.strip() == "":
            continue
        row = _status_row(raw)
        if row is None:
            return None
        rows.append(row)
    return tuple(rows)


def parse_hunk_lines(unified: str) -> dict[str, tuple[str, ...]] | None:
    """Lignes ajoutées ou retirées, par chemin du diff unifié."""
    if not isinstance(unified, str):
        return None
    current: str | None = None
    found: dict[str, list[str]] = {}
    for line in unified.splitlines():
        if line.startswith("diff --git "):
            current = _header_path(line)
            if current is None:
                return None
            found.setdefault(current, [])
            continue
        changed = _changed_line(line) if current is not None else None
        if current is not None and changed is not None:
            found[current].append(changed)
    return {path: tuple(lines) for path, lines in found.items()}


def write_step_summary(text: str, target: str | None = None) -> None:
    """Ajoute le résumé au fichier de synthèse du contrôle, s'il est fourni."""
    raw = os.environ.get("GITHUB_STEP_SUMMARY", "") if target is None else target
    if raw.strip() == "" or reference_refused(raw):
        return
    path = Path(raw)
    if path.is_symlink() or ".." in path.parts:
        return
    try:
        with path.open("a", encoding="utf-8") as handle:
            handle.write(text)
    except OSError:
        return


def path_under(path: str, declared: tuple[str, ...]) -> bool:
    """Vrai si le chemin est le répertoire déclaré ou un fichier dedans."""
    for item in declared:
        root = item.rstrip("/")
        if path == root or path.startswith(root + "/"):
            return True
    return False


def touched_paths(change: Change) -> tuple[str, ...]:
    """Chemin courant et, pour un renommage, l'ancien chemin."""
    if change.previous is None or change.previous == change.path:
        return (change.path,)
    return (change.previous, change.path)


def _declared_one(raw: str, prefix: str) -> str | None:
    text = raw.strip()
    if text == "":
        return ""
    name = text[len(prefix) :] if text.startswith(prefix) else text
    name = name.strip("/")
    if "/" in name:
        return None
    try:
        return acceptance_directory(name)
    except InvalidContractError:
        return None


def _collect_lock(
    change: Change,
    declared: tuple[str, ...],
    governance: tuple[str, ...],
    blocked: list[str],
    excepted: list[str],
) -> None:
    for path in touched_paths(change):
        if not path_under(path, declared):
            continue
        if path_is_governance(path, governance):
            excepted.append(path)
        else:
            blocked.append(path)


def _parse_zones(text: str) -> dict[str, tuple[str, ...]] | None:
    body = _zone_body(text)
    if body is None:
        return None
    found: dict[str, list[str]] = {}
    zone: str | None = None
    for line in body:
        zone, ok = _zone_line(line, zone, found)
        if not ok or zone is None:
            return None
    if not found:
        return None
    return {key: tuple(value) for key, value in found.items()}


def _zone_body(text: str) -> tuple[str, ...] | None:
    if not isinstance(text, str) or text.strip() == "":
        return None
    lines: list[str] = []
    opened = False
    for raw in text.splitlines():
        line = raw.split("#", 1)[0].rstrip()
        if line.strip() == "":
            continue
        if opened:
            lines.append(line)
            continue
        if line.strip() != "zones:":
            return None
        opened = True
    if not opened:
        return None
    return tuple(lines)


def _zone_line(
    line: str,
    zone: str | None,
    found: dict[str, list[str]],
) -> tuple[str | None, bool]:
    indent = len(line) - len(line.lstrip(" "))
    stripped = line.strip()
    if indent == 2 and stripped.endswith(":") and " " not in stripped:
        return _open_zone(stripped[:-1], found)
    if zone is not None and indent == 4 and stripped.startswith("- "):
        return _add_motif(zone, stripped[2:].strip().strip("'\""), found)
    return None, False


def _open_zone(name: str, found: dict[str, list[str]]) -> tuple[str | None, bool]:
    if name == "" or name in found or name == "gouvernance":
        return None, False
    found[name] = []
    return name, True


def _add_motif(
    zone: str,
    item: str,
    found: dict[str, list[str]],
) -> tuple[str | None, bool]:
    if item == "":
        return None, False
    found[zone].append(item)
    return zone, True


def _motif_ok(motif: str) -> bool:
    if motif == "" or "\x00" in motif or motif != motif.strip():
        return False
    if motif.startswith(HUNK_PREFIX):
        needle = motif[len(HUNK_PREFIX) :]
        return needle != "" and "*" not in needle and "/" not in needle
    body = motif[:-1] if motif.endswith("/") else motif
    if body == "" or body.startswith("/"):
        return False
    return all(part not in {"", ".", ".."} for part in body.split("/"))


def _hits_for(
    change: Change,
    motifs: Mapping[str, tuple[str, ...]],
    governance: tuple[str, ...],
) -> set[ZoneHit]:
    found: set[ZoneHit] = set()
    for path in touched_paths(change):
        found.update(_path_hits(path, motifs, governance))
    found.update(_hunk_hits(change.path, change.lines, motifs))
    return found


def _path_hits(
    path: str,
    motifs: Mapping[str, tuple[str, ...]],
    governance: tuple[str, ...],
) -> set[ZoneHit]:
    found = {
        ZoneHit(zone, path)
        for zone in CONFIG_ZONES
        if any(_path_motif(path, motif) for motif in motifs[zone])
    }
    if path_is_governance(path, governance):
        found.add(ZoneHit("gouvernance", path))
    return found


def _hunk_hits(
    path: str,
    lines: tuple[str, ...],
    motifs: Mapping[str, tuple[str, ...]],
) -> set[ZoneHit]:
    if not lines:
        return set()
    return {
        ZoneHit(zone, path)
        for zone in CONFIG_ZONES
        if any(_line_motif(lines, motif) for motif in motifs[zone])
    }


def _path_motif(path: str, motif: str) -> bool:
    if motif.startswith(HUNK_PREFIX):
        return False
    if "*" in motif:
        pattern = motif.rstrip("/")
        return fnmatch.fnmatchcase(path, pattern)
    if motif.endswith("/"):
        root = motif.rstrip("/")
        return path == root or path.startswith(root + "/")
    return path == motif


def _line_motif(lines: tuple[str, ...], motif: str) -> bool:
    if not motif.startswith(HUNK_PREFIX):
        return False
    needle = motif[len(HUNK_PREFIX) :]
    if needle == "":
        return False
    return any(needle in line for line in lines)


def _hit_key(item: ZoneHit) -> tuple[int, str]:
    return (ZONE_ORDER.index(item.zone), item.path)


def _status_row(raw: str) -> tuple[str, str, str | None] | None:
    parts = raw.split("\t")
    kind = _kind(parts[0]) if parts else None
    if kind is None or len(parts) not in {2, 3}:
        return None
    if kind in {"renamed", "copied"}:
        return _pair_row(kind, parts)
    if len(parts) != 2:
        return None
    path = _safe_repo_path(parts[1])
    if path is None:
        return None
    return (kind, path, None)


def _pair_row(kind: str, parts: list[str]) -> tuple[str, str, str | None] | None:
    if len(parts) != 3:
        return None
    previous = _safe_repo_path(parts[1])
    path = _safe_repo_path(parts[2])
    if previous is None or path is None:
        return None
    return (kind, path, previous)


def _kind(code: str) -> str | None:
    if code.startswith("R") and code[1:].isdigit():
        return "renamed"
    if code.startswith("C") and code[1:].isdigit():
        return "copied"
    return _KINDS.get(code)


def _hunk_lines(
    hunks: dict[str, tuple[str, ...]],
    path: str,
    previous: str | None,
) -> tuple[str, ...]:
    lines = hunks.get(path, ())
    if lines or previous is None:
        return lines
    return hunks.get(previous, ())


def _header_path(line: str) -> str | None:
    pair = _paths_from_git_header(line)
    if pair is None:
        return None
    return _safe_repo_path(pair[1])


def _paths_from_git_header(line: str) -> tuple[str, str] | None:
    prefix = "diff --git a/"
    if not line.startswith(prefix) or '"' in line:
        return None
    rest = line[len(prefix) :]
    index = rest.rfind(" b/")
    if index <= 0:
        return None
    return rest[:index], rest[index + 3 :]


def _changed_line(line: str) -> str | None:
    if line.startswith(("+++", "---", "@@", "diff ", "index ")):
        return None
    if line.startswith(("+", "-")):
        return line[1:]
    return None


def _safe_repo_path(path: str) -> str | None:
    if path.startswith("/") or "\\" in path or "\x00" in path or '"' in path:
        return None
    parts: list[str] = []
    for part in path.split("/"):
        if part in {"", "."}:
            continue
        if part == "..":
            return None
        parts.append(part)
    if not parts:
        return None
    return "/".join(parts)



def main(argv: list[str] | None = None, root: Path | None = None) -> int:
    """``verrou`` échoue sur un test verrouillé. ``zones`` marque sans échouer."""
    args = list(sys.argv[1:] if argv is None else argv)
    if not args or args[0] not in {"verrou", "zones"}:
        sys.stdout.write("commande illisible\n")
        return 2
    repo = root if root is not None else Path(__file__).resolve().parents[2]
    try:
        base = _choose_base(repo, _requested_base(args))
        return _run(args[0], repo, base)
    except (OSError, ValueError) as error:
        sys.stdout.write(_public_motif(error) + "\n")
        return 2

def _run(command: str, repo: Path, base: str) -> int:
    changes = _changes(repo, base)
    governance = load_governance_paths()
    if command == "verrou":
        return _finish_lock(repo, base, changes, governance)
    return _finish_zones(repo, changes, governance)


def _finish_lock(
    repo: Path,
    base: str,
    changes: tuple[Change, ...],
    governance: tuple[str, ...] | None,
) -> int:
    report = lock_report(changes, _declared(repo, base), governance)
    if report is None:
        raise ValueError("gouvernance illisible")
    sys.stdout.write(render_lock(report))
    if report.blocked:
        return 1
    return 0


def _finish_zones(
    repo: Path,
    changes: tuple[Change, ...],
    governance: tuple[str, ...] | None,
) -> int:
    motifs = _read_motifs(repo)
    report = zone_report(changes, motifs, governance)
    if report is None:
        raise ValueError("zones illisibles")
    rendered = render_zones(report)
    sys.stdout.write(rendered)
    if report.hits:
        _annotate(report)
        write_step_summary(rendered)
    return 0


def _read_motifs(repo: Path) -> dict[str, tuple[str, ...]]:
    try:
        text = (repo / ZONES_FILE).read_text(encoding="utf-8")
    except OSError as error:
        raise ValueError("zones illisibles") from error
    motifs = load_zone_motifs(text)
    if motifs is None:
        raise ValueError("zones illisibles")
    return motifs


def _annotate(report: ZoneReport) -> None:
    for hit in report.hits:
        if _annotable(hit.path):
            label = ZONE_LABELS[hit.zone]
            sys.stdout.write(f"::warning file={hit.path}::{REVIEW_MARK} ({label})\n")


def _annotable(path: str) -> bool:
    return not any(mark in path for mark in ("%", "\n", "\r", ",", ":"))


def _choose_base(root: Path, requested: str | None) -> str:
    if requested is not None and reference_refused(requested):
        raise ValueError("référence refusée")
    parent = _parent(root)
    chosen = resolve_base(requested, parent)
    if not _rev_ok(chosen):
        raise ValueError("référence refusée")
    if not _has_commit(root, chosen):
        raise ValueError("base absente du clone")
    return chosen


def _requested_base(args: list[str]) -> str | None:
    if "--base" not in args:
        env = os.environ.get("DIFF_CONTROL_BASE", "").strip()
        return env or None
    index = args.index("--base")
    if index + 1 >= len(args):
        raise ValueError("référence refusée")
    return args[index + 1]


def _parent(root: Path) -> str:
    try:
        text = _git(root, ["rev-parse", "HEAD^"]).strip()
    except OSError:
        return "HEAD"
    if _rev_ok(text):
        return text
    return "HEAD"


def _rev_ok(value: str) -> bool:
    if _REV.fullmatch(value) is None or ".." in value:
        return False
    return True


def _has_commit(root: Path, rev: str) -> bool:
    probe = subprocess.run(  # nosec B603, B607 # liste fixe
        ["git", "rev-parse", "--verify", "--quiet", rev + "^{commit}"],
        cwd=root,
        capture_output=True,
        text=True,
        check=False,
    )
    return probe.returncode == 0


def _changes(root: Path, base: str) -> tuple[Change, ...]:
    status = _git(root, ["diff", "--name-status", "--find-renames", f"{base}...HEAD"])
    rows = parse_name_status(status)
    if rows is None:
        raise ValueError("diff illisible")
    try:
        unified = _git(root, ["diff", "-U0", "--find-renames", f"{base}...HEAD"])
    except UnicodeDecodeError:
        # Contenu hors UTF-8 (souvent binaire) : le verrou L1 s'appuie sur
        # name-status (A/M/D + chemins), pas sur les hunks.
        return _changes_from_status(rows)
    changes = assemble(status, unified)
    if changes is None:
        raise ValueError("diff illisible")
    return changes


def _changes_from_status(
    rows: tuple[tuple[str, str, str | None], ...],
) -> tuple[Change, ...]:
    """Statut seul : le verrou L1 lit les chemins, pas le contenu des hunks."""
    return tuple(Change(path, kind, (), previous) for kind, path, previous in rows)


def _declared(root: Path, base: str) -> tuple[str, ...]:
    sha = _git(root, ["merge-base", base, "HEAD"]).strip()
    if not _rev_ok(sha):
        raise ValueError("base absente du clone")
    listing = _git(root, ["ls-tree", "-d", "--name-only", sha, ACCEPTANCE_ROOT + "/"])
    declared = declared_acceptance_paths(listing.splitlines())
    if declared is None:
        raise ValueError("mission illisible")
    return declared


def _git(root: Path, args: list[str]) -> str:
    result = subprocess.run(  # nosec B603, B607 # liste fixe
        ["git", *args],
        cwd=root,
        capture_output=True,
        check=False,
    )
    if result.returncode != 0:
        raise OSError("git a refusé la base du diff")
    return result.stdout.decode("utf-8")


def _public_motif(error: Exception) -> str:
    text = str(error).strip()
    if text in _MOTIFS:
        return text
    return "diff illisible"
