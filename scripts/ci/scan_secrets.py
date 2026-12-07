#!/usr/bin/env python3
"""Analyse les fichiers suivis et, avec --historique, toutes les refs git."""

from __future__ import annotations

import os
import re
import subprocess  # nosec B404 # liste fixe
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable


IGNORED_DIRS = frozenset({".git", ".venv", "__pycache__", ".pytest_cache", "dist", "build"})


@dataclass(frozen=True)
class SecretFinding:
    """Résultat d'une détection sans exposer la valeur du secret."""

    path: str
    line_number: int
    rule_name: str


def _build_rules() -> tuple[tuple[str, re.Pattern[str]], ...]:
    # Les préfixes sont assemblés dynamiquement afin d'éviter qu'un littéral
    # brut dans ce script ne provoque un faux positif sur lui-même.
    private_key_pattern = re.compile(
        r"BEGIN(?: [A-Z0-9]+)* " + r"PRIVATE KEY"
    )
    github_classic_token = re.compile(
        r"\b" + "gh" + r"p_[A-Za-z0-9_]+"
    )
    github_fine_grained_token = re.compile(
        r"\b" + "github_" + r"pat_[A-Za-z0-9_]+"
    )
    aws_access_key = re.compile(
        r"\b" + "AK" + r"IA[0-9A-Z]{8,}\b"
    )
    slack_bot_token = re.compile(
        r"\b" + "xo" + r"xb-[A-Za-z0-9-]+"
    )
    x_access_token = re.compile(
        r"x-access-" + r"token(?:\s*[:=]\s*\S+|@)"
    )
    assigned_password = re.compile(
        r"(?i)(?:^|[\s,;({\[])"
        r"(?:password|passwd|mot_de_passe|mot de passe)"
        r"\s*(?:=|:)\s*"
        r"(?!\s*(?:$|None\b|null\b|false\b|true\b|\"\"|''|os\.environ|os\.getenv|\$\{|<))"
        r"(?:\"[^\"\n]{1,}\"|'[^'\n]{1,}'|[^\s#\"'`,;)\]}]{2,})"
    )

    return (
        ("cle-privee", private_key_pattern),
        ("jeton-github-classique", github_classic_token),
        ("jeton-github-fin", github_fine_grained_token),
        ("cle-aws", aws_access_key),
        ("jeton-slack", slack_bot_token),
        ("jeton-x-access-token", x_access_token),
        ("mot-de-passe-assigne", assigned_password),
    )


SECRET_RULES = _build_rules()


def scan_text(content: str, *, path_label: str) -> list[SecretFinding]:
    """Analyse un texte ligne par ligne et retourne les marqueurs détectés."""
    findings: list[SecretFinding] = []
    for line_number, line in enumerate(content.splitlines(), start=1):
        for rule_name, pattern in SECRET_RULES:
            if pattern.search(line):
                findings.append(
                    SecretFinding(
                        path=path_label,
                        line_number=line_number,
                        rule_name=rule_name,
                    )
                )
    return findings


def scan_file(file_path: Path, *, root: Path) -> list[SecretFinding]:
    """Analyse un fichier texte en ignorant les fichiers binaires."""
    if not file_path.is_file():
        return []
    raw_bytes = file_path.read_bytes()
    if b"\x00" in raw_bytes:
        return []
    text = raw_bytes.decode("utf-8", errors="ignore")
    try:
        label = str(file_path.relative_to(root))
    except ValueError:
        label = str(file_path)
    return scan_text(text, path_label=label)


def iter_candidate_files(root: Path) -> list[Path]:
    """Liste les fichiers suivis (ou non ignorés) du dépôt en excluant .git."""
    git_dir = root / ".git"
    if git_dir.exists():
        result = subprocess.run(  # nosec B603, B607 # liste fixe
            ["git", "ls-files", "--cached", "--others", "--exclude-standard", "-z"],
            cwd=root,
            capture_output=True,
            check=False,
        )
        if result.returncode == 0:
            entries = [
                entry.decode("utf-8", errors="surrogateescape")
                for entry in result.stdout.split(b"\x00")
                if entry
            ]
            paths: list[Path] = []
            for rel_path in sorted(set(entries)):
                parts = Path(rel_path).parts
                if ".git" in parts:
                    continue
                candidate = root / rel_path
                if candidate.is_file():
                    paths.append(candidate)
            return paths

    paths = []
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(d for d in dirnames if d not in IGNORED_DIRS)
        for filename in sorted(filenames):
            paths.append(Path(dirpath) / filename)
    return paths


def scan_repository(root: Path) -> list[SecretFinding]:
    """Analyse l'ensemble des fichiers candidats d'un dépôt."""
    findings: list[SecretFinding] = []
    for file_path in iter_candidate_files(root):
        findings.extend(scan_file(file_path, root=root))
    return findings


def scan_history(root: Path) -> list[SecretFinding]:
    """Analyse `git log -p --all` sans considérer un échec git comme un dépôt sain."""
    result = subprocess.run(  # nosec B603, B607 # liste fixe
        ["git", "log", "-p", "--all"],
        cwd=root,
        capture_output=True,
        check=False,
    )
    if result.returncode != 0:
        raise OSError("historique git illisible")
    text = result.stdout.decode("utf-8", errors="surrogateescape")
    return scan_text(text, path_label="historique")


def _parse_args(args: list[str]) -> tuple[bool, Path] | None:
    historical = False
    positional: list[str] = []
    for arg in args:
        if arg == "--historique":
            historical = True
        elif arg.startswith("-"):
            return None
        else:
            positional.append(arg)
    if len(positional) > 1:
        return None
    root = Path(positional[0]).resolve() if positional else Path.cwd().resolve()
    return historical, root


def main(argv: Iterable[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    parsed = _parse_args(args)
    if parsed is None:
        sys.stderr.write("Usage : scan_secrets.py [--historique] [repertoire]\n")
        return 2
    historical, root = parsed
    if historical:
        try:
            findings = scan_history(root)
        except OSError:
            sys.stderr.write("Erreur : historique git illisible.\n")
            return 2
    else:
        findings = scan_repository(root)
    if findings:
        for finding in findings:
            print(
                f"Erreur : marqueur de secret détecté ({finding.rule_name}) "
                f"dans {finding.path}:{finding.line_number}",
                file=sys.stderr,
            )
        return 1
    print("Analyse des secrets réussie : aucun marqueur détecté.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
