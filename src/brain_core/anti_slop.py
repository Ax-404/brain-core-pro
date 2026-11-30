"""Contrôles anti-slop d'écriture et de code.

Les modes a, b et c sont enregistrés. Le mode a bloque, sauf un signal seul.
Le mode b ne fait pas échouer le passage à lui seul. Le mode design est
enregistré et n'est pas exécuté : ce dépôt n'a pas d'interface. La base du
diff vient de la demande ou du parent. ruff déjà présent suffit.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import tomllib
from dataclasses import dataclass
from pathlib import Path


DESIGN_MODE = "design"
DESIGN_EXECUTE = False
MODES = frozenset({"a", "b", "c"})
DUPLICATION_LINE_THRESHOLD = 6
FILE_LINE_SIGNAL = 500
DIFF_LINE_LIMIT = 1300
COMMIT_SUBJECT_MIN = 10
BOLD_MAX = 1
EMDASH_MAX = 2
HEADING_RATIO_NUMERATOR = 1
HEADING_RATIO_DENOMINATOR = 4

BANNED_TERMS = (
    "robuste",
    "fluide",
    "crucial",
    "il est important de noter",
    "plonger dans",
    "en conclusion",
    "n'hésitez pas",
    "révolutionnaire",
    "game-changer",
    "seamless",
    "delve",
    "leverage",
    "unlock",
    "elevate",
    "boost",
    "tapestry",
    "pivotal",
)
UNPROVEN_CLAIMS = (
    "production-ready",
    "entièrement sécurisé",
    "tests complets",
)
GENERIC_SUBJECTS = ("update file", "fix stuff", "refactor code")
NARRATIVE_MARKERS = (
    "on va ",
    "nous allons",
    "maintenant on",
    "cette fonction",
    "ensuite on",
)
CATCHALL_NAMES = ("utils", "helpers", "manager")
COMPLEXITY_LIMITS = {
    "C901": 10,
    "PLR0915": 50,
    "PLR0912": 12,
    "PLR0913": 6,
}
RUFF_CODES = (
    "C901",
    "PLR0915",
    "PLR0912",
    "PLR0913",
    "ERA001",
    "BLE001",
    "T201",
    "F401",
    "F841",
)
DEAD_CODES = frozenset({"F401", "F841", "ERA001"})
BROAD_CATCH_CODE = "BLE001"
PRINT_CODE = "T201"

_EMOJI = re.compile("[\U0001F300-\U0001FAFF\U00002600-\U000027BF\U0001F1E6-\U0001F1FF]")
_BOLD = re.compile(r"\*\*[^*\n]+\*\*|__[^_\n]+__")
_HEADING = re.compile(r"^#{1,6}\s+\S")
_HUNK = re.compile(r"^@@ -\d+(?:,\d+)? \+(\d+)(?:,(\d+))? @@")
_NOTE = "TO" + "DO"
_FIX = "FIX" + "ME"
_TODO = re.compile(r"(?i)#\s*(?:" + _NOTE + "|" + _FIX + r")\b")
_ISSUE_REF = re.compile(r"#\d+")
_SKIP = re.compile(r"(?i)(?:pytest\.mark\.(?:skip|xfail)|\.skip\b|\.xfail\b|skipTest\b)")
_ANY = re.compile(r"(?::\s*Any\b|->\s*Any\b|\[\s*Any\b|\bAny\s*[,\]]|\bimport\s+Any\b)")
_TYPE_IGNORE = re.compile(r"type:\s*ignore(?!\s*\[)")
_DEF_NAME = re.compile(r"(?im)^(?:async\s+def|def|class)\s+([A-Za-z_][A-Za-z0-9_]*)\b")


@dataclass(frozen=True)
class Rule:
    """Règle enregistrée. blocks faux : le signal ne bloque pas seul."""

    name: str
    modes: frozenset[str]
    blocks: bool


@dataclass(frozen=True)
class Finding:
    """Constat. where ne reprend pas le texte source."""

    rule: str
    blocks: bool
    where: str


@dataclass(frozen=True)
class WritingInput:
    """Textes déjà lus : documents, demande, messages de commit."""

    documents: tuple[tuple[str, str], ...] = ()
    demande: str = ""
    commits: tuple[str, ...] = ()


@dataclass(frozen=True)
class CodeFile:
    """Fichier Python du diff. added ne contient que les lignes nouvelles."""

    path: str
    added: tuple[str, ...]
    added_lines: frozenset[int]
    line_count: int


@dataclass(frozen=True)
class RuffHit:
    """Diagnostic ruff déjà filtré sur une ligne du diff."""

    code: str
    path: str
    line: int


WRITING_RULES = (
    Rule("termes", frozenset({"a"}), True),
    Rule("affirmations", frozenset({"a", "b"}), True),
    Rule("commit", frozenset({"a"}), True),
    Rule("emoji", frozenset({"a"}), True),
    Rule("gras", frozenset({"a", "c"}), False),
    Rule("cadratin", frozenset({"a", "b", "c"}), False),
    Rule("ratio", frozenset({"a", "b", "c"}), False),
)
CODE_RULES = (
    Rule("duplication", frozenset({"a"}), True),
    Rule("complexite", frozenset({"a"}), True),
    Rule("lignes-fichier", frozenset({"a", "c"}), False),
    Rule("code-mort", frozenset({"a"}), True),
    Rule("narratif", frozenset({"a", "b", "c"}), False),
    Rule("capture", frozenset({"a", "b"}), True),
    Rule("fourre-tout", frozenset({"a", "b", "c"}), False),
    Rule("todo", frozenset({"a"}), True),
    Rule("skip", frozenset({"a"}), True),
    Rule("annotation", frozenset({"a"}), True),
    Rule("print", frozenset({"a", "b"}), True),
    Rule("diff-taille", frozenset({"a", "b"}), True),
)
RULES = {rule.name: rule for rule in (*WRITING_RULES, *CODE_RULES)}


def status_for(mode: str, findings: tuple[Finding, ...]) -> int:
    """Code de sortie. b et c ne font pas échouer. Un signal seul non plus."""
    if mode == DESIGN_MODE or mode in {"b", "c"}:
        return 0
    if mode != "a":
        return 2
    if any(item.blocks for item in findings):
        return 1
    return 0


def resolve_base(requested: str | None, parent: str) -> str:
    """Demande, sinon parent. Une adresse est refusée."""
    if not isinstance(parent, str) or not parent.strip() or _is_address(parent):
        raise ValueError("parent illisible")
    if requested is None:
        return parent.strip()
    text = requested.strip()
    if not text or set(text) <= {"0"}:
        return parent.strip()
    if _is_address(text):
        raise ValueError("adresse refusée")
    return text


def code_is_selected(code: str, selected: frozenset[str]) -> bool:
    """Vrai si le dépôt lance déjà ce code, préfixe de lettres puis chiffres."""
    for item in selected:
        if code == item:
            return True
        if item.isalpha() and code.startswith(item) and code[len(item) :].isdigit():
            return True
    return False


def ruff_codes_to_run(selected: frozenset[str]) -> tuple[str, ...]:
    """Retire les codes déjà sélectionnés, pour ne pas les relancer."""
    return tuple(code for code in RUFF_CODES if not code_is_selected(code, selected))


def check_writing(mode: str, data: WritingInput) -> tuple[Finding, ...]:
    """Contrôle l'écriture. Le mode design ne lit rien."""
    if mode == DESIGN_MODE:
        return ()
    found = (
        *_terms(data, "termes", BANNED_TERMS),
        *_terms(data, "affirmations", UNPROVEN_CLAIMS),
        *_emoji(data),
        *_markup(data, "gras", _BOLD, BOLD_MAX),
        *_markup(data, "cadratin", None, EMDASH_MAX),
        *_headings(data),
        *_commits(data),
    )
    return _keep(mode, found)


def check_code(
    mode: str,
    files: tuple[CodeFile, ...],
    hits: tuple[RuffHit, ...] = (),
) -> tuple[Finding, ...]:
    """Contrôle le Python du diff. Le mode design ne lit rien."""
    if mode == DESIGN_MODE:
        return ()
    found = (
        *_duplication(files),
        *_ruff_hits(hits),
        *_file_length(files),
        *_added_text(files),
        *_diff_size(files),
    )
    return _keep(mode, found)


def project_select(text: str) -> frozenset[str]:
    """Lit select de ruff. Le reste du fichier n'est pas une règle anti-slop."""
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
    """Numéros de lignes ajoutées, pour les fichiers Python seulement."""
    current: str | None = None
    new_line = 0
    found: dict[str, set[int]] = {}
    for line in diff.splitlines():
        current, new_line, step = _diff_step(line, current, new_line, found)
        new_line += step
    return {path: frozenset(lines) for path, lines in found.items() if path.endswith(".py")}


def main_writing(argv: list[str] | None = None) -> int:
    """Point d'entrée du script d'écriture."""
    return _main(argv, kind="ecriture")


def main_code(argv: list[str] | None = None) -> int:
    """Point d'entrée du script de code."""
    return _main(argv, kind="code")


def _main(argv: list[str] | None, *, kind: str) -> int:
    args = sys.argv[1:] if argv is None else argv
    mode = _option(args, "--mode") or _env("ANTI_SLOP_MODE") or "a"
    if _mode_guard(mode):
        sys.stdout.write("design non exécuté\n")
        return 0
    if mode not in MODES:
        return 2
    root = _root()
    try:
        base = resolve_base(_option(args, "--base") or _env("ANTI_SLOP_BASE"), _git_parent(root))
        findings = _collect(kind, root, base, args)
    except (OSError, ValueError):
        return 2
    for item in findings:
        sys.stdout.write(f"{item.rule} {item.where}\n")
    return status_for(mode, findings)


def _collect(kind: str, root: Path, base: str, args: list[str]) -> tuple[Finding, ...]:
    mode = _option(args, "--mode") or _env("ANTI_SLOP_MODE") or "a"
    if kind == "ecriture":
        demande = _option(args, "--demande")
        if demande is None:
            demande = _env("ANTI_SLOP_DEMANDE")
        data = WritingInput(
            documents=_read_documents(root),
            demande=demande,
            commits=_read_commits(root, base),
        )
        return check_writing(mode, data)
    files, hits = _read_code(root, base)
    return check_code(mode, files, hits)


def _terms(data: WritingInput, rule: str, terms: tuple[str, ...]) -> tuple[Finding, ...]:
    found: list[Finding] = []
    blocks = RULES[rule].blocks
    for where, text in _pieces(data):
        folded = _fold(text)
        if any(_contains_term(folded, term) for term in terms):
            found.append(Finding(rule, blocks, where))
    return tuple(found)


def _emoji(data: WritingInput) -> tuple[Finding, ...]:
    blocks = RULES["emoji"].blocks
    return tuple(
        Finding("emoji", blocks, where)
        for where, text in _pieces(data)
        if _EMOJI.search(text) is not None
    )


def _markup(
    data: WritingInput,
    rule: str,
    pattern: re.Pattern[str] | None,
    limit: int,
) -> tuple[Finding, ...]:
    blocks = RULES[rule].blocks
    found: list[Finding] = []
    for where, text in _pieces(data):
        for paragraph in re.split(r"\n\s*\n", text):
            count = _paragraph_count(paragraph, rule, pattern)
            if count > limit:
                found.append(Finding(rule, blocks, where))
                break
    return tuple(found)


def _headings(data: WritingInput) -> tuple[Finding, ...]:
    blocks = RULES["ratio"].blocks
    found: list[Finding] = []
    for where, text in data.documents:
        nonempty = [line for line in text.splitlines() if line.strip()]
        titles = [line for line in nonempty if _HEADING.match(line)]
        if len(titles) * HEADING_RATIO_DENOMINATOR > len(nonempty) * HEADING_RATIO_NUMERATOR:
            found.append(Finding("ratio", blocks, where))
    return tuple(found)


def _commits(data: WritingInput) -> tuple[Finding, ...]:
    blocks = RULES["commit"].blocks
    found: list[Finding] = []
    for index, message in enumerate(data.commits, start=1):
        subject = message.splitlines()[0].strip() if message.splitlines() else ""
        if subject.casefold().startswith("merge "):
            continue
        generic = subject.casefold() in GENERIC_SUBJECTS
        if generic or len(subject) < COMMIT_SUBJECT_MIN:
            found.append(Finding("commit", blocks, f"commit:{index}"))
    return tuple(found)


def _duplication(files: tuple[CodeFile, ...]) -> tuple[Finding, ...]:
    lines = [line.strip() for item in files for line in item.added if line.strip()]
    threshold = DUPLICATION_LINE_THRESHOLD
    if len(lines) < threshold * 2:
        return ()
    seen: dict[tuple[str, ...], int] = {}
    for index in range(len(lines) - threshold + 1):
        window = tuple(lines[index : index + threshold])
        seen[window] = seen.get(window, 0) + 1
    if any(count >= 2 for count in seen.values()):
        return (Finding("duplication", True, "diff"),)
    return ()


def _ruff_hits(hits: tuple[RuffHit, ...]) -> tuple[Finding, ...]:
    found: list[Finding] = []
    for hit in hits:
        rule = _rule_for_ruff(hit.code)
        if rule is None:
            continue
        found.append(Finding(rule, RULES[rule].blocks, f"{hit.path}:{hit.line}"))
    return tuple(found)


def _file_length(files: tuple[CodeFile, ...]) -> tuple[Finding, ...]:
    blocks = RULES["lignes-fichier"].blocks
    return tuple(
        Finding("lignes-fichier", blocks, item.path)
        for item in files
        if item.line_count > FILE_LINE_SIGNAL
    )


def _added_text(files: tuple[CodeFile, ...]) -> tuple[Finding, ...]:
    found: list[Finding] = []
    for item in files:
        found.extend(_file_added(item))
    return tuple(found)


def _file_added(item: CodeFile) -> tuple[Finding, ...]:
    found: list[Finding] = []
    names = {name.casefold() for name in CATCHALL_NAMES}
    if Path(item.path).stem.casefold() in names:
        found.append(Finding("fourre-tout", False, item.path))
    for line in item.added:
        found.extend(_line_added(item.path, line, names))
    return tuple(found)


def _line_added(path: str, line: str, names: set[str]) -> tuple[Finding, ...]:
    found: list[Finding] = []
    folded = line.casefold()
    if line.lstrip().startswith("#") and any(marker in folded for marker in NARRATIVE_MARKERS):
        found.append(Finding("narratif", False, path))
    matched = _DEF_NAME.match(line)
    if matched is not None and matched.group(1).casefold() in names:
        found.append(Finding("fourre-tout", False, path))
    if _TODO.search(line) is not None and _ISSUE_REF.search(line) is None:
        found.append(Finding("todo", True, path))
    if _is_test_path(path) and _SKIP.search(line) is not None and _ISSUE_REF.search(line) is None:
        found.append(Finding("skip", True, path))
    if _ANY.search(line) is not None or _TYPE_IGNORE.search(line) is not None:
        found.append(Finding("annotation", True, path))
    return tuple(found)


def _diff_size(files: tuple[CodeFile, ...]) -> tuple[Finding, ...]:
    total = sum(len(item.added) for item in files)
    if total > DIFF_LINE_LIMIT:
        return (Finding("diff-taille", True, "diff"),)
    return ()


def _keep(mode: str, found: tuple[Finding, ...]) -> tuple[Finding, ...]:
    if mode not in MODES:
        return ()
    return tuple(item for item in found if mode in RULES[item.rule].modes)


def _pieces(data: WritingInput) -> tuple[tuple[str, str], ...]:
    items = list(data.documents)
    if data.demande.strip():
        items.append(("demande", data.demande))
    items.extend(_commit_pieces(data))
    return tuple(items)


def _commit_pieces(data: WritingInput) -> tuple[tuple[str, str], ...]:
    items: list[tuple[str, str]] = []
    for index, message in enumerate(data.commits, start=1):
        lines = message.splitlines()
        subject = lines[0].strip() if lines else ""
        if subject.casefold().startswith("merge "):
            continue
        items.append((f"commit:{index}", message))
    return tuple(items)


def _fold(text: str) -> str:
    return text.casefold().replace("’", "'").replace("`", "'")


def _contains_term(folded: str, term: str) -> bool:
    needle = _fold(term)
    if " " in needle or "'" in needle:
        return needle in folded
    return re.search(rf"\b{re.escape(needle)}\b", folded) is not None


def _paragraph_count(
    paragraph: str,
    rule: str,
    pattern: re.Pattern[str] | None,
) -> int:
    if rule == "cadratin":
        return paragraph.count("—")
    if pattern is None:
        return 0
    return len(pattern.findall(paragraph))


def _rule_for_ruff(code: str) -> str | None:
    if code in COMPLEXITY_LIMITS:
        return "complexite"
    if code in DEAD_CODES:
        return "code-mort"
    if code == BROAD_CATCH_CODE:
        return "capture"
    if code == PRINT_CODE:
        return "print"
    return None


def _is_test_path(path: str) -> bool:
    name = Path(path).name
    return "/tests/" in f"/{path}" or name.startswith("test_") or "/test_" in f"/{path}"


def _is_address(value: str) -> bool:
    return (":" + "//") in value or "@" in value


def _option(args: list[str], name: str) -> str | None:
    if name not in args:
        return None
    index = args.index(name)
    if index + 1 >= len(args):
        return None
    return args[index + 1]


def _env(name: str) -> str:
    return os.environ.get(name, "")


def _root() -> Path:
    return Path(__file__).resolve().parents[2]


def _git_parent(root: Path) -> str:
    return _git(root, ["rev-parse", "HEAD^"]).strip()


def _git(root: Path, args: list[str]) -> str:
    result = subprocess.run(
        ["git", *args],
        cwd=root,
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode != 0:
        raise OSError("git a refusé la base du diff")
    return result.stdout


def _read_documents(root: Path) -> tuple[tuple[str, str], ...]:
    paths = [root / "README.md"]
    docs = root / "docs"
    if docs.is_dir():
        paths.extend(sorted(docs.rglob("*.md")))
    found: list[tuple[str, str]] = []
    for path in paths:
        if path.is_file():
            relative = path.relative_to(root).as_posix()
            found.append((relative, path.read_text(encoding="utf-8")))
    return tuple(found)


def _read_commits(root: Path, base: str) -> tuple[str, ...]:
    text = _git(root, ["log", "--no-merges", "--format=%s%n%b%x1e", f"{base}..HEAD"])
    return tuple(item.strip("\n") for item in text.split("\x1e") if item.strip())


def _read_code(root: Path, base: str) -> tuple[tuple[CodeFile, ...], tuple[RuffHit, ...]]:
    diff = _git(root, ["diff", "-U0", f"{base}...HEAD"])
    numbers = parse_added_python(diff)
    files: list[CodeFile] = []
    for path, lines in sorted(numbers.items()):
        full = root / path
        if not full.is_file():
            continue
        content = full.read_text(encoding="utf-8")
        content_lines = content.splitlines()
        added = tuple(
            content_lines[number - 1]
            for number in sorted(lines)
            if 0 < number <= len(content_lines)
        )
        files.append(
            CodeFile(
                path=path,
                added=added,
                added_lines=lines,
                line_count=len(content_lines),
            )
        )
    return tuple(files), _run_ruff(root, tuple(item.path for item in files), numbers)


def _run_ruff(
    root: Path,
    paths: tuple[str, ...],
    numbers: dict[str, frozenset[int]],
) -> tuple[RuffHit, ...]:
    selected = project_select((root / "pyproject.toml").read_text(encoding="utf-8"))
    codes = ruff_codes_to_run(selected)
    if not codes or not paths:
        return ()
    command = [
        "ruff",
        "check",
        "--isolated",
        "--select",
        ",".join(codes),
        "--output-format",
        "json",
        "--config",
        f"lint.mccabe.max-complexity = {COMPLEXITY_LIMITS['C901']}",
        "--config",
        f"lint.pylint.max-statements = {COMPLEXITY_LIMITS['PLR0915']}",
        "--config",
        f"lint.pylint.max-branches = {COMPLEXITY_LIMITS['PLR0912']}",
        "--config",
        f"lint.pylint.max-args = {COMPLEXITY_LIMITS['PLR0913']}",
        *paths,
    ]
    result = subprocess.run(command, cwd=root, capture_output=True, text=True, check=False)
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
    if not isinstance(code, str) or not isinstance(filename, str) or not isinstance(location, dict):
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


def _mode_guard(mode: str) -> bool:
    """Le design reste enregistré sans exécution."""
    return mode == DESIGN_MODE and not DESIGN_EXECUTE
