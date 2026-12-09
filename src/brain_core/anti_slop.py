"""Contrôles anti-slop. Listes et seuils : docs/regles-anti-slop.yml."""

from __future__ import annotations

import json
import os
import re
import subprocess  # nosec B404 # liste fixe
import sys
import tomllib
from dataclasses import dataclass
from pathlib import Path

_EMOJI = re.compile("[\U0001F300-\U0001FAFF\U00002600-\U000027BF\U0001F1E6-\U0001F1FF]")
_BOLD = re.compile(r"\*\*[^*\n]+\*\*|__[^_\n]+__")
_HEADING = re.compile(r"^#{1,6}\s+\S")
_FENCE = re.compile(r"```.*?```", re.DOTALL)
_INLINE = re.compile(r"`[^`\n]*`")
_HUNK = re.compile(r"^@@ -\d+(?:,\d+)? \+(\d+)(?:,(\d+))? @@")
_NOTE = "TO" + "DO"
_FIX = "FIX" + "ME"
_TODO = re.compile(r"(?i)#\s*(?:" + _NOTE + "|" + _FIX + r")\b")
_ISSUE_REF = re.compile(r"#\d+")
_WIDE = "An" + "y"
_ANY = re.compile(
    r"(?::\s*"
    + _WIDE
    + r"\b|->\s*"
    + _WIDE
    + r"\b|\[\s*"
    + _WIDE
    + r"\b|\b"
    + _WIDE
    + r"\s*[,\]]|\bimport\s+"
    + _WIDE
    + r"\b)"
)
_TYPE_IGNORE = re.compile(r"type:\s*ignore(?!\s*\[[^\[\]]*\S[^\[\]]*\])")
_DEF_NAME = re.compile(r"(?im)^(?:async\s+def|def|class)\s+([A-Za-z_][A-Za-z0-9_]*)\b")
_RUFF_CONFIG = {
    "C901": "lint.mccabe.max-complexity",
    "PLR0915": "lint.pylint.max-statements",
    "PLR0912": "lint.pylint.max-branches",
    "PLR0913": "lint.pylint.max-args",
}
RULES_FILE = "docs/regles-anti-slop.yml"
@dataclass(frozen=True)
class RuleSpec:

    name: str
    modes: frozenset[str]
    blocks: bool
    terms: tuple[str, ...] = ()
    subjects: tuple[str, ...] = ()
    names: tuple[str, ...] = ()
    maximum: float | None = None
    lines: int | None = None
    ratio: float | None = None
    subject_min: int | None = None
@dataclass(frozen=True)
class RuffSpec:

    code: str
    rule: str
    limit: int | None = None
@dataclass(frozen=True)
class LoadedRules:

    secrets_forbidden: bool
    direct_write_forbidden: bool
    design_applies_to: str
    design_execute: bool
    writing: dict[str, RuleSpec]
    code: dict[str, RuleSpec]
    ruff: tuple[RuffSpec, ...]

    def spec(self, name: str) -> RuleSpec:
        if name in self.writing:
            return self.writing[name]
        return self.code[name]
@dataclass(frozen=True)
class Finding:

    rule: str
    blocks: bool
    where: str
@dataclass(frozen=True)
class WritingInput:

    documents: tuple[tuple[str, str], ...] = ()
    demande: str = ""
    commits: tuple[str, ...] = ()
@dataclass(frozen=True)
class CodeFile:

    path: str
    added: tuple[str, ...]
    added_lines: frozenset[int]
    line_count: int
@dataclass(frozen=True)
class RuffHit:

    code: str
    path: str
    line: int
def load_rules(text: str) -> LoadedRules:
    raw = _parse_yaml(text)
    design = _mapping(raw.get("design"))
    return LoadedRules(
        secrets_forbidden=raw.get("secrets_interdits") is True,
        direct_write_forbidden=raw.get("ecriture_directe_branche_defaut_interdite") is True,
        design_applies_to=str(design.get("applies_to", "")),
        design_execute=design.get("execute") is True,
        writing=_rules(_mapping(raw.get("ecriture"))),
        code=_rules(_mapping(raw.get("code"))),
        ruff=_ruff_specs(raw.get("code")),
    )
def status_for(mode: str, findings: tuple[Finding, ...]) -> int:
    if mode == "design" or mode in {"b", "c"}:
        return 0
    if mode != "a":
        return 2
    if any(item.blocks for item in findings):
        return 1
    return 0
def reference_refused(value: str) -> bool:
    text = value.strip()
    if not text:
        return False
    if text.startswith("-"):
        return True
    return (":" + "//") in text or "@" in text
def resolve_base(requested: str | None, parent: str) -> str:
    if not isinstance(parent, str) or not parent.strip() or reference_refused(parent):
        raise ValueError("parent refusé")
    if requested is None:
        return parent.strip()
    text = requested.strip()
    if not text or set(text) <= {"0"}:
        return parent.strip()
    if reference_refused(text):
        raise ValueError("référence refusée")
    return text
def code_is_selected(code: str, selected: frozenset[str]) -> bool:
    for item in selected:
        if code == item:
            return True
        if item.isalpha() and code.startswith(item) and code[len(item) :].isdigit():
            return True
    return False
def ruff_codes_to_run(selected: frozenset[str], rules: LoadedRules) -> tuple[str, ...]:
    return tuple(item.code for item in rules.ruff if not code_is_selected(item.code, selected))
def ruff_command(paths: tuple[str, ...], selected: frozenset[str], rules: LoadedRules) -> list[str]:
    codes = ruff_codes_to_run(selected, rules)
    command = [
        "ruff",
        "check",
        "--isolated",
        "--select",
        ",".join(codes),
        "--output-format",
        "json",
    ]
    for entry in rules.ruff:
        key = _RUFF_CONFIG.get(entry.code)
        if key is not None and entry.limit is not None:
            command.extend(["--config", f"{key} = {entry.limit}"])
    command.extend(paths)
    return command
def select_documents(
    changed: tuple[str, ...],
    contents: dict[str, str],
) -> tuple[tuple[str, str], ...]:
    found: list[tuple[str, str]] = []
    for path in changed:
        if path == RULES_FILE or not _is_document(path):
            continue
        text = contents.get(path)
        if text is not None:
            found.append((path, text))
    return tuple(found)
def diff_churn(diff: str) -> int:
    total = 0
    for line in diff.splitlines():
        if line.startswith(("+++", "---", "diff ", "index ", "@@")):
            continue
        if line.startswith(("+", "-")):
            total += 1
    return total
def check_writing(mode: str, data: WritingInput, rules: LoadedRules) -> tuple[Finding, ...]:
    if _design_stopped(mode, rules):
        return ()
    found = (
        *_terms(data, rules),
        *_emoji(data, rules),
        *_markup(data, rules, "gras"),
        *_markup(data, rules, "cadratin"),
        *_headings(data, rules),
        *_commits(data, rules),
    )
    return _keep(mode, found, rules)
def check_code(
    mode: str,
    files: tuple[CodeFile, ...],
    rules: LoadedRules,
    hits: tuple[RuffHit, ...] = (),
    churn: int = 0,
) -> tuple[Finding, ...]:
    if _design_stopped(mode, rules):
        return ()
    found = (
        *_duplication(files, rules, churn),
        *_ruff_hits(hits, rules),
        *_file_length(files, rules),
        *_added_text(files, rules),
        *_diff_size(rules, churn),
    )
    return _keep(mode, found, rules)
def project_select(text: str) -> frozenset[str]:
    if not isinstance(text, str):
        return frozenset()
    loaded = tomllib.loads(text)
    tool = loaded.get("tool")
    if not isinstance(tool, dict):
        return frozenset()
    ruff = tool.get("ruff")
    if not isinstance(ruff, dict):
        return frozenset()
    lint = ruff.get("lint")
    if not isinstance(lint, dict):
        return frozenset()
    select = lint.get("select")
    if not isinstance(select, list):
        return frozenset()
    return frozenset(item for item in select if isinstance(item, str))
def parse_added_python(diff: str) -> dict[str, frozenset[int]]:
    current: str | None = None
    new_line = 0
    found: dict[str, set[int]] = {}
    for line in diff.splitlines():
        current, new_line, step = _diff_step(line, current, new_line, found)
        new_line += step
    return {path: frozenset(lines) for path, lines in found.items() if path.endswith(".py")}
def main_writing(argv: list[str] | None = None, root: Path | None = None) -> int:
    return _main(argv, kind="ecriture", root=root)
def main_code(argv: list[str] | None = None, root: Path | None = None) -> int:
    return _main(argv, kind="code", root=root)
def _main(argv: list[str] | None, *, kind: str, root: Path | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    mode = _option(args, "--mode") or os.environ.get("ANTI_SLOP_MODE", "") or "a"
    repo = root if root is not None else Path(__file__).resolve().parents[2]
    try:
        rules = load_rules((repo / RULES_FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return _fail("règles illisibles")
    if _design_stopped(mode, rules):
        sys.stdout.write("design non exécuté\n")
        return 0
    if mode not in {"a", "b", "c"}:
        return _fail("mode inconnu")
    requested = _requested_base(args)
    if requested is not None and reference_refused(requested):
        return _fail("référence refusée")
    try:
        base = _choose_base(repo, requested)
        findings = _collect(kind, repo, base, mode, rules, args)
    except (OSError, ValueError) as error:
        return _fail(str(error))
    for item in findings:
        sys.stdout.write(f"{item.rule} {item.where}\n")
    return status_for(mode, findings)
def _fail(motif: str) -> int:
    sys.stdout.write(motif.rstrip() + "\n")
    return 2
def _choose_base(root: Path, requested: str | None) -> str:
    if requested is not None and reference_refused(requested):
        raise ValueError("référence refusée")
    given = "" if requested is None else requested.strip()
    if given and not set(given) <= {"0"}:
        if not _has_commit(root, given):
            raise OSError("base absente du clone")
        return given
    parent = _git(root, ["rev-parse", "HEAD^"]).strip()
    return resolve_base(requested, parent)
def _has_commit(root: Path, rev: str) -> bool:
    probe = subprocess.run(  # nosec B603, B607 # liste fixe
        ["git", "rev-parse", "--verify", "--quiet", rev + "^{commit}"],
        cwd=root,
        capture_output=True,
        text=True,
        check=False,
    )
    return probe.returncode == 0
def _collect(
    kind: str,
    root: Path,
    base: str,
    mode: str,
    rules: LoadedRules,
    args: list[str],
) -> tuple[Finding, ...]:
    if kind == "ecriture":
        demande = _option(args, "--demande")
        if demande is None:
            demande = os.environ.get("ANTI_SLOP_DEMANDE", "")
        data = WritingInput(
            documents=_read_changed_documents(root, base),
            demande=demande,
            commits=_read_commits(root, base),
        )
        return check_writing(mode, data, rules)
    files, hits, churn = _read_code(root, base, rules)
    return check_code(mode, files, rules, hits, churn)
def _design_stopped(mode: str, rules: LoadedRules) -> bool:
    if mode != "design":
        return False
    return not rules.design_execute or rules.design_applies_to == "interface"
def _terms(data: WritingInput, rules: LoadedRules) -> tuple[Finding, ...]:
    found: list[Finding] = []
    for name in ("termes", "affirmations"):
        spec = rules.writing[name]
        for where, text in _pieces(data):
            folded = _collapse(text)
            if any(_contains_term(folded, term) for term in spec.terms):
                found.append(Finding(name, spec.blocks, where))
    return tuple(found)
def _emoji(data: WritingInput, rules: LoadedRules) -> tuple[Finding, ...]:
    spec = rules.writing["emoji"]
    return tuple(
        Finding("emoji", spec.blocks, where)
        for where, text in _pieces(data)
        if _EMOJI.search(text) is not None
    )
def _markup(data: WritingInput, rules: LoadedRules, name: str) -> tuple[Finding, ...]:
    spec = rules.writing[name]
    if spec.maximum is None:
        return ()
    limit = int(spec.maximum)
    found: list[Finding] = []
    for where, text in _pieces(data):
        visible = _outside_code(text, inline=True)
        for paragraph in re.split(r"\n\s*\n", visible):
            count = paragraph.count("—") if name == "cadratin" else len(_BOLD.findall(paragraph))
            if count > limit:
                found.append(Finding(name, spec.blocks, where))
                break
    return tuple(found)
def _headings(data: WritingInput, rules: LoadedRules) -> tuple[Finding, ...]:
    spec = rules.writing["ratio"]
    if spec.maximum is None:
        return ()
    found: list[Finding] = []
    for where, text in data.documents:
        if _ratio_exceeds(_outside_code(text, inline=False), spec.maximum):
            found.append(Finding("ratio", spec.blocks, where))
    return tuple(found)
def _commits(data: WritingInput, rules: LoadedRules) -> tuple[Finding, ...]:
    spec = rules.writing["commit"]
    subjects = {item.casefold() for item in spec.subjects}
    found: list[Finding] = []
    for index, message in enumerate(data.commits, start=1):
        lines = message.splitlines()
        subject = lines[0].strip() if lines else ""
        if subject.casefold().startswith("merge "):
            continue
        short = spec.subject_min is not None and len(subject) < spec.subject_min
        if subject.casefold() in subjects or short:
            found.append(Finding("commit", spec.blocks, f"commit:{index}"))
    return tuple(found)
def _duplication(files: tuple[CodeFile, ...], rules: LoadedRules, churn: int) -> tuple[Finding, ...]:
    spec = rules.code["duplication"]
    if spec.lines is None or spec.ratio is None:
        return ()
    window = spec.lines
    ratio = spec.ratio
    lines = [line.strip() for item in files for line in item.added if line.strip()]
    extra = _repeated_lines(lines, window)
    if extra < window or churn <= 0 or extra / churn < ratio:
        return ()
    return (Finding("duplication", spec.blocks, "diff"),)
def _ruff_hits(hits: tuple[RuffHit, ...], rules: LoadedRules) -> tuple[Finding, ...]:
    found: list[Finding] = []
    entries = tuple(sorted(rules.ruff, key=lambda item: len(item.code), reverse=True))
    for hit in hits:
        entry = _entry_for(hit.code, entries)
        if entry is None or entry.rule not in rules.code:
            continue
        spec = rules.code[entry.rule]
        found.append(Finding(entry.rule, spec.blocks, f"{hit.path}:{hit.line}"))
    return tuple(found)
def _file_length(files: tuple[CodeFile, ...], rules: LoadedRules) -> tuple[Finding, ...]:
    spec = rules.code["lignes-fichier"]
    if spec.maximum is None:
        return ()
    limit = int(spec.maximum)
    return tuple(
        Finding("lignes-fichier", spec.blocks, item.path)
        for item in files
        if item.line_count > limit
    )
def _added_text(files: tuple[CodeFile, ...], rules: LoadedRules) -> tuple[Finding, ...]:
    found: list[Finding] = []
    for item in files:
        found.extend(_file_added(item, rules))
    return tuple(found)
def _file_added(item: CodeFile, rules: LoadedRules) -> tuple[Finding, ...]:
    names = {name.casefold() for name in rules.code["fourre-tout"].names}
    found: list[Finding] = []
    if Path(item.path).stem.casefold() in names:
        found.append(Finding("fourre-tout", False, item.path))
    for line in item.added:
        found.extend(_line_added(item.path, line, names, rules))
    return tuple(found)
def _line_added(path: str, line: str, names: set[str], rules: LoadedRules) -> tuple[Finding, ...]:
    found: list[Finding] = []
    if _is_narrative(line, rules.code["narratif"].terms):
        found.append(Finding("narratif", False, path))
    matched = _DEF_NAME.match(line)
    if matched is not None and matched.group(1).casefold() in names:
        found.append(Finding("fourre-tout", False, path))
    if _TODO.search(line) is not None and _ISSUE_REF.search(line) is None:
        found.append(Finding("todo", True, path))
    if _skip_line(path, line, rules):
        found.append(Finding("skip", True, path))
    if _ANY.search(line) is not None or _TYPE_IGNORE.search(line) is not None:
        found.append(Finding("annotation", True, path))
    return tuple(found)
def _diff_size(rules: LoadedRules, churn: int) -> tuple[Finding, ...]:
    spec = rules.code["diff-taille"]
    if spec.maximum is None:
        return ()
    limit = int(spec.maximum)
    if churn > limit:
        return (Finding("diff-taille", spec.blocks, "diff"),)
    return ()
def _keep(mode: str, found: tuple[Finding, ...], rules: LoadedRules) -> tuple[Finding, ...]:
    if mode not in {"a", "b", "c"}:
        return ()
    return tuple(item for item in found if mode in rules.spec(item.rule).modes)
def _pieces(data: WritingInput) -> tuple[tuple[str, str], ...]:
    items = list(data.documents)
    if data.demande.strip():
        items.append(("demande", data.demande))
    for index, message in enumerate(data.commits, start=1):
        lines = message.splitlines()
        subject = lines[0].strip() if lines else ""
        if not subject.casefold().startswith("merge "):
            items.append((f"commit:{index}", message))
    return tuple(items)
def _collapse(text: str) -> str:
    folded = text.casefold().replace("’", "'").replace("`", "'")
    return re.sub(r"\s+", " ", folded)
def _contains_term(folded: str, term: str) -> bool:
    needle = _collapse(term)
    if " " in needle or "'" in needle:
        return needle in folded
    return re.search(rf"\b{re.escape(needle)}\b", folded) is not None
def _outside_code(text: str, *, inline: bool) -> str:
    visible = _FENCE.sub("", text)
    if inline:
        return _INLINE.sub("", visible)
    return visible
def _ratio_exceeds(text: str, maximum: float) -> bool:
    lines = [line for line in text.splitlines() if line.strip()]
    titles = [line for line in lines if _HEADING.match(line)]
    prose = [line for line in lines if not _HEADING.match(line)]
    if not prose:
        return bool(titles)
    return len(titles) / len(prose) > maximum
def _repeated_lines(lines: list[str], window: int) -> int:
    if window <= 0 or len(lines) < window * 2:
        return 0
    positions: dict[tuple[str, ...], list[int]] = {}
    for index in range(len(lines) - window + 1):
        key = tuple(lines[index : index + window])
        positions.setdefault(key, []).append(index)
    extra = 0
    for starts in positions.values():
        picked: list[int] = []
        for start in starts:
            if not picked or start >= picked[-1] + window:
                picked.append(start)
        if len(picked) >= 2:
            extra += window * (len(picked) - 1)
    return extra
def _entry_for(code: str, entries: tuple[RuffSpec, ...]) -> RuffSpec | None:
    for entry in entries:
        rest = code[len(entry.code) :]
        if code == entry.code or (code.startswith(entry.code) and rest.isdigit()):
            return entry
    return None
def _is_narrative(line: str, markers: tuple[str, ...]) -> bool:
    stripped = line.lstrip()
    if not stripped.startswith("#"):
        return False
    body = stripped[1:].strip().casefold()
    for marker in markers:
        text = marker.lstrip("#").strip().casefold()
        if text and body.startswith(text):
            return True
    return False
def _skip_line(path: str, line: str, rules: LoadedRules) -> bool:
    if not _is_test_path(path) or _ISSUE_REF.search(line) is not None:
        return False
    if re.search(r"(?i)\b(?:pytest|unittest)\b", line) is None:
        return False
    return any(re.search(rf"(?i)\b{re.escape(name)}\b", line) for name in rules.code["skip"].names)
def _is_test_path(path: str) -> bool:
    name = Path(path).name
    return "/tests/" in f"/{path}" or name.startswith("test_")
def _is_document(path: str) -> bool:
    name = Path(path).name.casefold()
    if name.startswith("readme"):
        return True
    return path.startswith("docs/") and path.endswith(".md")
def _option(args: list[str], name: str) -> str | None:
    if name not in args:
        return None
    index = args.index(name)
    if index + 1 >= len(args):
        return None
    return args[index + 1]
def _requested_base(args: list[str]) -> str | None:
    option = _option(args, "--base")
    if option is not None:
        return option
    return os.environ.get("ANTI_SLOP_BASE", "") or None
def _git(root: Path, args: list[str]) -> str:
    result = subprocess.run(  # nosec B603, B607 # liste fixe
        ["git", *args],
        cwd=root,
        capture_output=True,
        check=False,
    )
    if result.returncode != 0:
        raise OSError("git a refusé la base du diff")
    # Un diff peut contenir un fichier binaire (octet hors UTF-8) : ne pas planter.
    return result.stdout.decode("utf-8", errors="replace")
def _read_changed_documents(root: Path, base: str) -> tuple[tuple[str, str], ...]:
    names = tuple(
        item
        for item in _git(root, ["diff", "--name-only", f"{base}...HEAD"]).splitlines()
        if item
    )
    contents: dict[str, str] = {}
    for path in names:
        if not _is_document(path):
            continue
        full = root / path
        if full.is_file():
            try:
                contents[path] = full.read_text(encoding="utf-8")
            except UnicodeDecodeError:
                continue
    return select_documents(names, contents)
def _read_commits(root: Path, base: str) -> tuple[str, ...]:
    text = _git(root, ["log", "--no-merges", "--format=%s%n%b%x1e", f"{base}..HEAD"])
    return tuple(item.strip("\n") for item in text.split("\x1e") if item.strip())
def _read_code(
    root: Path,
    base: str,
    rules: LoadedRules,
) -> tuple[tuple[CodeFile, ...], tuple[RuffHit, ...], int]:
    diff = _git(root, ["diff", "-U0", f"{base}...HEAD"])
    numbers = parse_added_python(diff)
    files: list[CodeFile] = []
    for path, lines in sorted(numbers.items()):
        full = root / path
        if not full.is_file():
            continue
        try:
            content_lines = full.read_text(encoding="utf-8").splitlines()
        except UnicodeDecodeError:
            continue
        added = tuple(
            content_lines[number - 1]
            for number in sorted(lines)
            if 0 < number <= len(content_lines)
        )
        files.append(CodeFile(path, added, lines, len(content_lines)))
    hits = _run_ruff(root, tuple(item.path for item in files), numbers, rules)
    return tuple(files), hits, diff_churn(diff)
def _run_ruff(
    root: Path,
    paths: tuple[str, ...],
    numbers: dict[str, frozenset[int]],
    rules: LoadedRules,
) -> tuple[RuffHit, ...]:
    selected = project_select((root / "pyproject.toml").read_text(encoding="utf-8"))
    if not ruff_codes_to_run(selected, rules) or not paths:
        return ()
    command = ruff_command(paths, selected, rules)
    result = subprocess.run(command, cwd=root, capture_output=True, text=True, check=False)  # nosec B603 # liste fixe
    if result.returncode not in {0, 1}:
        raise OSError("ruff a refusé le contrôle")
    return _parse_ruff(result.stdout, numbers)
def _parse_ruff(payload: str, numbers: dict[str, frozenset[int]]) -> tuple[RuffHit, ...]:
    if not payload.strip():
        return ()
    raw = json.loads(payload)
    if not isinstance(raw, list):
        raise OSError("ruff a rendu un résultat illisible")
    found: list[RuffHit] = []
    for item in raw:
        hit = _one_hit(item, numbers)
        if hit is not None:
            found.append(hit)
    return tuple(found)
def _one_hit(item: object, numbers: dict[str, frozenset[int]]) -> RuffHit | None:
    if not isinstance(item, dict):
        return None
    code = item.get("code")
    filename = item.get("filename")
    location = item.get("location")
    if not isinstance(code, str) or not isinstance(filename, str):
        return None
    if not isinstance(location, dict):
        return None
    row = location.get("row")
    if not isinstance(row, int):
        return None
    path = filename.replace("\\", "/")
    added = numbers.get(path)
    if added is None or row not in added:
        return None
    return RuffHit(code=code, path=path, line=row)
def _diff_step(
    line: str,
    current: str | None,
    new_line: int,
    found: dict[str, set[int]],
) -> tuple[str | None, int, int]:
    if line.startswith("+++ b/"):
        path = line[6:]
        found.setdefault(path, set())
        return path, new_line, 0
    hunk = _HUNK.match(line)
    if hunk is not None:
        return current, int(hunk.group(1)), 0
    if current is None or not line or line.startswith(("diff ", "--- ", "index ", "@@")):
        return current, new_line, 0
    if line.startswith("+"):
        found.setdefault(current, set()).add(new_line)
        return current, new_line, 1
    if line.startswith("-"):
        return current, new_line, 0
    if line.startswith(" "):
        return current, new_line, 1
    return current, new_line, 0
def _rules(section: dict[str, object]) -> dict[str, RuleSpec]:
    found: dict[str, RuleSpec] = {}
    for name, value in section.items():
        if name == "ruff" or not isinstance(value, dict):
            continue
        found[name] = _rule_spec(name, value)
    return found
def _rule_spec(name: str, value: dict[str, object]) -> RuleSpec:
    return RuleSpec(
        name=name,
        modes=_modes(value.get("modes")),
        blocks=value.get("bloque") is True,
        terms=_strings(value.get("liste")),
        subjects=_strings(value.get("sujets")),
        names=_strings(value.get("noms")),
        maximum=_number(value.get("max")),
        lines=_integer(value.get("lignes")),
        ratio=_number(value.get("ratio")),
        subject_min=_integer(value.get("sujet_min")),
    )
def _ruff_specs(section: object) -> tuple[RuffSpec, ...]:
    if not isinstance(section, dict):
        return ()
    raw = section.get("ruff")
    if not isinstance(raw, list):
        return ()
    found: list[RuffSpec] = []
    for item in raw:
        if not isinstance(item, dict):
            continue
        code = item.get("code")
        rule = item.get("regle")
        if not isinstance(code, str) or not isinstance(rule, str):
            continue
        found.append(RuffSpec(code=code, rule=rule, limit=_integer(item.get("seuil"))))
    return tuple(found)
def _modes(value: object) -> frozenset[str]:
    if not isinstance(value, list):
        return frozenset()
    return frozenset(item for item in value if isinstance(item, str))
def _strings(value: object) -> tuple[str, ...]:
    if not isinstance(value, list):
        return ()
    return tuple(item for item in value if isinstance(item, str))
def _number(value: object) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value)
def _integer(value: object) -> int | None:
    if isinstance(value, bool) or not isinstance(value, int):
        return None
    return value
def _mapping(value: object) -> dict[str, object]:
    if isinstance(value, dict):
        return value
    return {}
class _YamlLines:

    def __init__(self, text: str) -> None:
        self.rows: list[tuple[int, str]] = []
        for raw in text.splitlines():
            stripped = raw.strip()
            if not stripped or stripped.startswith("#"):
                continue
            self.rows.append((len(raw) - len(raw.lstrip(" ")), stripped))
        self.index = 0

    def peek(self) -> tuple[int, str] | None:
        if self.index >= len(self.rows):
            return None
        return self.rows[self.index]

    def take(self) -> tuple[int, str]:
        item = self.rows[self.index]
        self.index += 1
        return item
def _parse_yaml(text: str) -> dict[str, object]:
    lines = _YamlLines(text)
    loaded = _read_block(lines, 0)
    if not isinstance(loaded, dict):
        raise ValueError("règles illisibles")
    return loaded
def _read_block(lines: _YamlLines, indent: int) -> dict[str, object]:
    result: dict[str, object] = {}
    while True:
        item = lines.peek()
        if item is None or item[0] < indent or item[1].startswith("- "):
            break
        if item[0] != indent:
            break
        _, text = lines.take()
        key, value = _split_key(text, lines, indent)
        result[key] = value
    return result
def _split_key(text: str, lines: _YamlLines, indent: int) -> tuple[str, object]:
    if text.endswith(":") and ": " not in text:
        return text[:-1], _read_child(lines, indent)
    key, _, rest = text.partition(": ")
    return key, _parse_scalar(rest)
def _read_child(lines: _YamlLines, indent: int) -> object:
    item = lines.peek()
    if item is None or item[0] <= indent:
        return {}
    if item[1].startswith("- "):
        return _read_list(lines, item[0])
    return _read_block(lines, item[0])
def _read_list(lines: _YamlLines, indent: int) -> list[object]:
    items: list[object] = []
    while True:
        item = lines.peek()
        if item is None or item[0] != indent or not item[1].startswith("- "):
            break
        _, text = lines.take()
        items.append(_read_item(text[2:], lines, indent))
    return items
def _read_item(body: str, lines: _YamlLines, indent: int) -> object:
    if ": " not in body and not body.endswith(":"):
        return _parse_scalar(body)
    mapping: dict[str, object] = {}
    key, value = _split_key(body, lines, indent)
    mapping[key] = value
    child = lines.peek()
    if child is not None and child[0] > indent and not child[1].startswith("- "):
        mapping.update(_read_block(lines, child[0]))
    return mapping
def _parse_scalar(raw: str) -> object:
    if raw in {"true", "false"}:
        return raw == "true"
    if re.fullmatch(r"-?\d+", raw):
        return int(raw)
    if re.fullmatch(r"-?\d+\.\d+", raw):
        return float(raw)
    if raw.startswith("[") and raw.endswith("]"):
        return _parse_inline(raw[1:-1])
    return _unquote(raw)
def _parse_inline(raw: str) -> list[object]:
    if not raw.strip():
        return []
    return [_parse_scalar(part.strip()) for part in raw.split(",")]
def _unquote(raw: str) -> str:
    if len(raw) >= 2 and raw[0] == raw[-1] and raw[0] in {'"', "'"}:
        return raw[1:-1]
    return raw
