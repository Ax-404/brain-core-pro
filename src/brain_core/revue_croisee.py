"""Contrôle L3 : modèles auteur et relecteur distincts, revue déclarée.

La déclaration vit dans le corps de la pull request (canal déjà lu en CI).
Sur un événement hors pull_request sans corps, rien n'est exigé. La CI
vérifie la cohérence déclarative, pas l'attestation prouvée du modèle.
"""

from __future__ import annotations

import os
import sys
from dataclasses import dataclass

QUIET_MARK = "l3: rien a verifier"
OK_MARK = "l3: modeles distincts"

_AUTHOR_KEY = "auteur-modele"
_REVIEWER_KEY = "relecteur-modele"
_REVUE_KEY = "revue"
_REVUE_OK = "presente"

_REASON_QUIET = "quiet"
_REASON_OK = "ok"
_REASON_MISSING_AUTHOR = "champ_auteur_manquant"
_REASON_MISSING_REVIEWER = "champ_relecteur_manquant"
_REASON_SAME = "meme_modele"
_REASON_FALSIFIED = "champ_falsifie"
_REASON_REVUE_ABSENTE = "revue_absente"


@dataclass(frozen=True)
class RevueReport:
    """Résultat du contrôle L3. ok faux bloque le job ``test``."""

    ok: bool
    reason: str
    author_model: str = ""
    reviewer_model: str = ""

    def __post_init__(self) -> None:
        if type(self.ok) is not bool:
            raise ValueError("Le rapport L3 est invalide.")
        if not isinstance(self.reason, str) or self.reason.strip() == "":
            raise ValueError("Le rapport L3 est invalide.")


def parse_declaration(text: str) -> dict[str, str]:
    """Lit les clés ``auteur-modele``, ``relecteur-modele`` et ``revue``."""
    if not isinstance(text, str):
        return {}
    found: dict[str, str] = {}
    for raw in text.splitlines():
        line = raw.strip()
        if line == "" or ":" not in line:
            continue
        key, _, value = line.partition(":")
        name = key.strip().casefold()
        if name not in {_AUTHOR_KEY, _REVIEWER_KEY, _REVUE_KEY}:
            continue
        found[name] = value.strip()
    return found


def evaluate(demande: str, *, event: str = "") -> RevueReport:
    """Évalue la déclaration. Hors pull_request sans texte : sortie calme."""
    body = demande if isinstance(demande, str) else ""
    kind = event if isinstance(event, str) else ""
    if kind.casefold() != "pull_request" and body.strip() == "":
        return RevueReport(ok=True, reason=_REASON_QUIET)
    fields = parse_declaration(body)
    author_raw = fields.get(_AUTHOR_KEY)
    reviewer_raw = fields.get(_REVIEWER_KEY)
    revue_raw = fields.get(_REVUE_KEY)
    if author_raw is None or author_raw == "":
        return RevueReport(ok=False, reason=_REASON_MISSING_AUTHOR)
    if reviewer_raw is None or reviewer_raw == "":
        return RevueReport(ok=False, reason=_REASON_MISSING_REVIEWER)
    author = _token(author_raw)
    reviewer = _token(reviewer_raw)
    if author is None or reviewer is None:
        return RevueReport(ok=False, reason=_REASON_FALSIFIED)
    if _same_model(author, reviewer):
        return RevueReport(
            ok=False,
            reason=_REASON_SAME,
            author_model=author,
            reviewer_model=reviewer,
        )
    if revue_raw is None or revue_raw.casefold() != _REVUE_OK:
        return RevueReport(
            ok=False,
            reason=_REASON_REVUE_ABSENTE,
            author_model=author,
            reviewer_model=reviewer,
        )
    return RevueReport(
        ok=True,
        reason=_REASON_OK,
        author_model=author,
        reviewer_model=reviewer,
    )


def render(report: RevueReport) -> str:
    """Texte court pour la CI et la synthèse d'étape."""
    if report.reason == _REASON_QUIET:
        return QUIET_MARK + "\n"
    if report.ok:
        return (
            f"{OK_MARK}\n"
            f"auteur-modele: {report.author_model}\n"
            f"relecteur-modele: {report.reviewer_model}\n"
        )
    return f"l3: refus ({report.reason})\n"


def main(argv: list[str] | None = None) -> int:
    """Point d'entrée CI. Lit le corps de PR et l'événement."""
    args = list(sys.argv[1:] if argv is None else argv)
    demande = _option(args, "--demande")
    if demande is None:
        demande = os.environ.get("L3_REVUE_DEMANDE", "")
    event = _option(args, "--event")
    if event is None:
        event = os.environ.get("L3_REVUE_EVENT", "")
    report = evaluate(demande, event=event)
    text = render(report)
    sys.stdout.write(text)
    _write_step_summary(text)
    return 0 if report.ok else 1


def _token(value: str) -> str | None:
    if not isinstance(value, str) or not value.strip() or value != value.strip():
        return None
    if any(mark in value for mark in ("://", "@", "/", "\\", " ", "\t")):
        return None
    return value


def _same_model(left: str, right: str) -> bool:
    return left.casefold() == right.casefold()


def _option(args: list[str], name: str) -> str | None:
    prefix = name + "="
    for index, item in enumerate(args):
        if item == name and index + 1 < len(args):
            return args[index + 1]
        if item.startswith(prefix):
            return item[len(prefix) :]
    return None


def _write_step_summary(text: str) -> None:
    raw = os.environ.get("GITHUB_STEP_SUMMARY", "")
    if raw.strip() == "":
        return
    path_text = raw
    if ".." in path_text.split("/"):
        return
    try:
        with open(path_text, "a", encoding="utf-8") as handle:
            handle.write(text)
    except OSError:
        return


if __name__ == "__main__":
    raise SystemExit(main())
