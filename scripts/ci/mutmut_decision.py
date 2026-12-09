#!/usr/bin/env python3
"""Mutation testing borné aux modules de décision.

Sur une pull request : seulement les modules de décision présents dans le
diff. La nuit (``--full``) : tous les modules listés. Le seuil vient de
``docs/seuil-mutmut.yml``. Aucun secret.
"""

from __future__ import annotations

import os
import re
import subprocess  # nosec B404 # liste fixe
import sys
import time
from dataclasses import dataclass
from pathlib import Path


SEUIL_FILE = Path("docs") / "seuil-mutmut.yml"
PYPROJECT = Path("pyproject.toml")
_MODULE = re.compile(r"^src/brain_core/[A-Za-z0-9_./-]+\.py$")
_MUTMUT_SECTION = re.compile(r"\[tool\.mutmut\][\s\S]*?(?=\n\[|\Z)")
_STATUS_LINE = re.compile(
    r"(?P<label>killed|survived|timeout|suspicious|skipped|untested)\s*[:=]?\s*(?P<count>\d+)",
    re.IGNORECASE,
)
_EMOJI_SUMMARY = re.compile(
    r"🎉\s*(?P<killed>\d+).*?🙁\s*(?P<survived>\d+)",
    re.DOTALL,
)
_EMOJI_TIMEOUT = re.compile(r"⏰\s*(?P<timeout>\d+)")
_EMOJI_SUSPICIOUS = re.compile(r"🤔\s*(?P<suspicious>\d+)")


@dataclass(frozen=True)
class SeuilConfig:
    """Seuil versionné et modules de décision autorisés."""

    modules: tuple[str, ...]
    seuil: float


def parse_seuil(text: str) -> SeuilConfig:
    """Lit le YAML minimal du seuil (modules + nombre), sans dépendance YAML."""
    modules: list[str] = []
    seuil: float | None = None
    in_modules = False
    for raw_line in text.splitlines():
        line = raw_line.split("#", 1)[0].rstrip()
        if not line.strip():
            continue
        stripped = line.strip()
        if stripped == "modules:":
            in_modules = True
            continue
        if in_modules:
            if line[:1] not in (" ", "\t"):
                in_modules = False
            elif stripped.startswith("- "):
                item = stripped[2:].strip().strip("'\"")
                if _MODULE.fullmatch(item) is None:
                    raise ValueError("module refuse")
                modules.append(item)
                continue
            else:
                raise ValueError("modules illisibles")
        if stripped.startswith("seuil:"):
            raw = stripped.split(":", 1)[1].strip()
            try:
                seuil = float(raw)
            except ValueError as exc:
                raise ValueError("seuil refuse") from exc
    if not modules or seuil is None or not 0 < seuil <= 1:
        raise ValueError("seuil illisible")
    return SeuilConfig(modules=tuple(modules), seuil=seuil)


def changed_paths(base: str) -> tuple[str, ...]:
    """Chemins touchés depuis la base du diff."""
    completed = subprocess.run(  # nosec B603, B607 # liste fixe
        ["git", "diff", "--name-only", f"{base}...HEAD"],
        check=False,
        capture_output=True,
        text=True,
    )
    if completed.returncode != 0:
        raise ValueError("diff illisible")
    return tuple(line.strip() for line in completed.stdout.splitlines() if line.strip())


def selected_modules(
    all_modules: tuple[str, ...],
    changed: tuple[str, ...],
    *,
    full: bool,
) -> tuple[str, ...]:
    """Modules à muter : tous la nuit, intersection avec le diff sinon."""
    if full:
        return all_modules
    changed_set = set(changed)
    return tuple(path for path in all_modules if path in changed_set)


def score_from_output(text: str) -> tuple[int, int]:
    """Tués et survivants (+ timeouts traités comme non tués)."""
    if "traceback (most recent call last)" in text.lower() and "🎉" not in text:
        raise ValueError("score mutmut illisible")
    emoji_matches = list(_EMOJI_SUMMARY.finditer(text))
    if emoji_matches:
        emoji = emoji_matches[-1]
        killed = int(emoji.group("killed"))
        survived = int(emoji.group("survived"))
        # Timeouts/suspects sur la même ligne finale.
        line = emoji.group(0)
        timeout = _EMOJI_TIMEOUT.search(line)
        suspicious = _EMOJI_SUSPICIOUS.search(line)
        if timeout is not None:
            survived += int(timeout.group("timeout"))
        if suspicious is not None:
            survived += int(suspicious.group("suspicious"))
        return killed, survived
    counts = {label.lower(): 0 for label in ("killed", "survived", "timeout", "suspicious")}
    seen = False
    for match in _STATUS_LINE.finditer(text):
        label = match.group("label").lower()
        if label in counts:
            counts[label] = int(match.group("count"))
            seen = True
    killed = counts["killed"]
    survived = counts["survived"] + counts["timeout"] + counts["suspicious"]
    if not seen and killed == 0 and survived == 0:
        raise ValueError("score mutmut illisible")
    return killed, survived


def mutation_score(killed: int, survived: int) -> float:
    """Score tués / (tués + non tués). Sans mutant : 1.0."""
    total = killed + survived
    if total == 0:
        return 1.0
    return killed / total


def render_only_mutate(modules: tuple[str, ...], base_section: str) -> str:
    """Réécrit ``only_mutate`` dans une section ``[tool.mutmut]`` existante."""
    cleaned: list[str] = []
    skipping = False
    for line in base_section.splitlines():
        stripped = line.strip()
        if stripped.startswith("only_mutate"):
            skipping = "[" in stripped and not stripped.rstrip().endswith("]")
            if stripped.rstrip().endswith("]") and "[" in stripped:
                skipping = False
            continue
        if stripped.startswith("use_git_change_detection"):
            continue
        if skipping:
            if stripped == "]" or stripped.startswith("]"):
                skipping = False
            continue
        cleaned.append(line)
    while cleaned and cleaned[-1].strip() == "":
        cleaned.pop()
    cleaned.append("only_mutate = [")
    for module in modules:
        cleaned.append(f'  "{module}",')
    cleaned.append("]")
    cleaned.append("use_git_change_detection = false")
    text = "\n".join(cleaned)
    if not text.endswith("\n"):
        text += "\n"
    return text


def run_mutmut(modules: tuple[str, ...]) -> tuple[str, float]:
    """Patch le pyproject le temps du run, restaure ensuite."""
    original = PYPROJECT.read_text(encoding="utf-8")
    match = _MUTMUT_SECTION.search(original)
    if match is None:
        raise ValueError("section mutmut absente")
    patched = original[: match.start()] + render_only_mutate(modules, match.group(0)) + original[match.end() :]
    PYPROJECT.write_text(patched, encoding="utf-8")
    started = time.monotonic()
    try:
        completed = subprocess.run(  # nosec B603 # liste fixe
            [sys.executable, "-m", "mutmut", "run"],
            check=False,
            capture_output=True,
            text=True,
        )
    finally:
        PYPROJECT.write_text(original, encoding="utf-8")
    elapsed = time.monotonic() - started
    output = (completed.stdout or "") + "\n" + (completed.stderr or "")
    return output, elapsed


def main(argv: list[str] | None = None) -> int:
    """Point d'entrée CI."""
    args = list(sys.argv[1:] if argv is None else argv)
    full = "--full" in args
    config = parse_seuil(SEUIL_FILE.read_text(encoding="utf-8"))
    if full:
        modules = config.modules
    else:
        base = os.environ.get("MUTMUT_BASE") or os.environ.get("DIFF_CONTROL_BASE") or ""
        if not base or base == "0" * 40:
            sys.stderr.write("base mutmut absente : passage ignore\n")
            return 0
        try:
            modules = selected_modules(config.modules, changed_paths(base), full=False)
        except ValueError as exc:
            sys.stderr.write(f"{exc}\n")
            return 1
        if not modules:
            sys.stdout.write("aucun module de decision dans le diff\n")
            return 0
    sys.stdout.write("modules: " + ", ".join(modules) + "\n")
    try:
        output, elapsed = run_mutmut(modules)
    except ValueError as exc:
        sys.stderr.write(f"{exc}\n")
        return 1
    sys.stdout.write(output)
    sys.stdout.write(f"\nruntime_secondes={elapsed:.1f}\n")
    try:
        killed, survived = score_from_output(output)
    except ValueError:
        lowered = output.lower()
        if "0 mutant" in lowered or "no mutant" in lowered:
            killed, survived = 0, 0
        else:
            sys.stderr.write("score mutmut illisible\n")
            return 1
    score = mutation_score(killed, survived)
    sys.stdout.write(
        f"score={score:.4f} seuil={config.seuil:.4f} killed={killed} survived={survived}\n"
    )
    if score + 1e-12 < config.seuil:
        sys.stderr.write("seuil mutmut non atteint\n")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
