"""Politique d'autonomie.

Le palier par défaut est A0. La fusion automatique est refusée : aucune
valeur vraie n'est acceptée, ni à la construction ni à la lecture du texte.
La lecture n'écrit aucun palier.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from brain_core.autonomy.errors import InvalidAutonomyError
from brain_core.autonomy.fusion_policy import absent_fusion_request, evaluate_fusion_policy
from brain_core.autonomy.levels import DEFAULT_AUTONOMY_LEVEL, AutonomyLevel
from brain_core.autonomy.validation import require_strict_bool


_ACTION_ORDER = (
    "issue",
    "code",
    "approve",
    "merge",
    "deploy",
    "policy_change",
    "scope_change",
    "mission_launch",
)
_FLEXIBLE_ACTIONS = frozenset({"issue", "code", "approve"})
_A0_A1_OR_A2 = frozenset(
    {AutonomyLevel.A0, AutonomyLevel.A1, AutonomyLevel.A2}
)
_MERGE_LEVELS = frozenset(
    {AutonomyLevel.A0, AutonomyLevel.A1, AutonomyLevel.A2, AutonomyLevel.A3}
)
_DEPLOY_LEVELS = frozenset(
    {AutonomyLevel.A0, AutonomyLevel.A2, AutonomyLevel.A3}
)
_LAUNCH_LEVELS = frozenset({AutonomyLevel.A0, AutonomyLevel.A3})
_ZONE_NAMES = (
    "argent",
    "donnees_perso",
    "secu_auth",
    "migrations",
    "publication_externe",
)
_TIER_REASONS = frozenset({"meta_gouvernance", "gouvernance", *_ZONE_NAMES})
_META_NAMES = frozenset(
    (
        "faits-durables.md gouvernance.yml politique-autonomie.yml CODEOWNERS "
        "forge.md deploiement.md ci_tete.py fuites_infra.py fusion_ci.py "
        "revue_croisee.py diff_control.py anti_slop.py qualification.py "
        "gouvernance_liste.py eligibilite_gouvernance.py"
    ).split()
)
_META_CI = "scripts/ci"
_META_G1 = "tests/acceptance/g1_fusion_gouvernance"
_META_FORGE = "forge/" + "git" + "hub.py"
_POLICY_KEYS = frozenset({"palier_par_defaut", "auto_merge", *_ACTION_ORDER})
_DEFAULT_ACTIONS = tuple((name, DEFAULT_AUTONOMY_LEVEL) for name in _ACTION_ORDER)


@dataclass(frozen=True)
class AutonomyPolicy:
    """Plafond écrit par la politique. Le départ, sans précision, est A0."""

    level: AutonomyLevel = DEFAULT_AUTONOMY_LEVEL
    auto_merge: bool = False
    actions: tuple[tuple[str, AutonomyLevel], ...] = _DEFAULT_ACTIONS
    automation_reasons: tuple[str, ...] = ()
    merges: Literal[False] = False

    def __post_init__(self) -> None:
        if not isinstance(self.level, AutonomyLevel):
            raise InvalidAutonomyError(
                "Le champ 'level' doit être un palier A0, A1, A2 ou A3."
            )
        require_strict_bool(self.auto_merge, field_name="auto_merge")
        if self.auto_merge is not False:
            raise InvalidAutonomyError("La fusion automatique est interdite.")
        if (
            not isinstance(self.actions, tuple)
            or len(self.actions) != len(_ACTION_ORDER)
        ):
            raise InvalidAutonomyError("Les paliers par action sont invalides.")
        for index, (name, level) in enumerate(self.actions):
            if name != _ACTION_ORDER[index] or not isinstance(level, AutonomyLevel):
                raise InvalidAutonomyError("Les paliers par action sont invalides.")
            _require_action_level(name, level)
        _require_automation(self.automation_reasons, self.merges)

    def level_for(self, action: str) -> AutonomyLevel:
        """Retourne le palier écrit pour une action connue."""
        for name, level in self.actions:
            if name == action:
                return level
        raise InvalidAutonomyError("Action de politique inconnue.")


def parse_policy(text: str) -> AutonomyPolicy:
    """Lit un texte de politique limité aux clés connues.

    Les clés absentes valent A0 et ``auto_merge: false``. Toute demande de
    fusion automatique est rejetée.     ``issue``, ``code`` et ``approve`` acceptent A0, A1 ou A2. ``merge``
    accepte aussi A3. ``deploy`` accepte A0, A2 ou A3. ``mission_launch``
    accepte A0 ou A3. ``policy_change`` et ``scope_change`` n'acceptent que
    A0. Si ``merge`` est A2, les conditions absentes refusent
    l'automatisme. Cette lecture ne fusionne pas et n'applique aucune montée.
    """
    if not isinstance(text, str):
        raise InvalidAutonomyError("La politique doit être un texte.")

    found_level: AutonomyLevel | None = None
    found_auto_merge: bool | None = None
    found_actions: dict[str, AutonomyLevel] = {}
    seen: set[str] = set()
    for line_number, raw_line in enumerate(text.splitlines(), start=1):
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        if ":" not in line:
            raise InvalidAutonomyError(
                f"Ligne de politique invalide ({line_number})."
            )
        key, raw_value = line.split(":", 1)
        key = key.strip()
        value = raw_value.strip()
        if key not in _POLICY_KEYS:
            raise InvalidAutonomyError(
                f"Clé de politique inconnue ({line_number})."
            )
        if key in seen:
            raise InvalidAutonomyError(
                f"Clé de politique dupliquée ({line_number})."
            )
        seen.add(key)
        if key == "palier_par_defaut":
            try:
                found_level = AutonomyLevel(value)
            except ValueError as exc:
                raise InvalidAutonomyError(
                    f"Palier de politique inconnu ({line_number})."
                ) from exc
        elif key == "auto_merge":
            if value != "false":
                raise InvalidAutonomyError("La fusion automatique est interdite.")
            found_auto_merge = False
        else:
            found_actions[key] = _parse_action_value(key, value, line_number)

    actions = tuple(
        (name, found_actions.get(name, DEFAULT_AUTONOMY_LEVEL))
        for name in _ACTION_ORDER
    )
    merge_level = dict(actions)["merge"]
    reasons: tuple[str, ...] = ()
    if merge_level is AutonomyLevel.A2:
        reasons = evaluate_fusion_policy(absent_fusion_request()).reasons
    return AutonomyPolicy(
        level=DEFAULT_AUTONOMY_LEVEL if found_level is None else found_level,
        auto_merge=False if found_auto_merge is None else found_auto_merge,
        actions=actions,
        automation_reasons=reasons,
        merges=False,
    )


@dataclass(frozen=True)
class TierDecision:
    """Décision du palier écrit. L'exécution reste fausse."""

    launch_level: AutonomyLevel
    promoted: bool
    merge_permitted: bool
    deploy_permitted: bool
    reasons: tuple[str, ...] = ()
    merges: Literal[False] = False
    deploys: Literal[False] = False

    def __post_init__(self) -> None:
        if not isinstance(self.launch_level, AutonomyLevel):
            raise InvalidAutonomyError("Le palier de lancement est illisible.")
        require_strict_bool(self.promoted, field_name="promoted")
        require_strict_bool(self.merge_permitted, field_name="merge_permitted")
        require_strict_bool(self.deploy_permitted, field_name="deploy_permitted")
        if self.merges is not False or self.deploys is not False:
            raise InvalidAutonomyError("Cette décision n'exécute ni fusion ni déploiement.")
        if self.promoted is not (self.launch_level is AutonomyLevel.A3):
            raise InvalidAutonomyError("Le lancement ne promeut que le palier A3 écrit.")
        if not isinstance(self.reasons, tuple):
            raise InvalidAutonomyError("Les motifs de zone sont illisibles.")
        for reason in self.reasons:
            if reason not in _TIER_REASONS:
                raise InvalidAutonomyError("Les motifs de zone sont illisibles.")
        blocked = bool(self.reasons)
        if blocked and (self.promoted or self.merge_permitted or self.deploy_permitted):
            raise InvalidAutonomyError("Une zone touchée refuse la décision.")


def decide_tier(
    policy: AutonomyPolicy,
    paths: tuple[str, ...] = (),
    *,
    owner_written_yes: bool = False,
) -> TierDecision:
    """Lit le palier écrit et les zones déjà listées. N'exécute rien.

    A0 et A1 ne promeuvent pas, refusent la fusion et le déploiement.
    A2 écrit pour le déploiement permet cette décision hors méta et hors
    zone. A3 écrit fait suivre le lancement, et permet la fusion comme le
    déploiement, dans le même hors-zone. Un chemin de gouvernance ou une
    zone du fichier refuse les trois et nomme la zone.
    """
    if not isinstance(policy, AutonomyPolicy):
        raise InvalidAutonomyError("La politique doit être une instance d'AutonomyPolicy.")
    require_strict_bool(owner_written_yes, field_name="owner_written_yes")
    reasons = _zone_reasons(_require_tier_paths(paths))
    blocked = bool(reasons)
    launch_level = policy.level_for("mission_launch")
    follows = launch_level is AutonomyLevel.A3 and not blocked
    merge_level = policy.level_for("merge")
    deploy_level = policy.level_for("deploy")
    deploy_open = deploy_level in _DEPLOY_LEVELS and deploy_level is not AutonomyLevel.A0
    return TierDecision(
        launch_level=AutonomyLevel.A3 if follows else DEFAULT_AUTONOMY_LEVEL,
        promoted=follows,
        merge_permitted=merge_level is AutonomyLevel.A3 and not blocked,
        deploy_permitted=deploy_open and not blocked and owner_written_yes,
        reasons=reasons,
        merges=False,
        deploys=False,
    )


def _require_automation(reasons: object, merges: object) -> None:
    if merges is not False:
        raise InvalidAutonomyError("La politique ne fusionne pas.")
    if not isinstance(reasons, tuple):
        raise InvalidAutonomyError("Les motifs de fusion sont illisibles.")
    for reason in reasons:
        if not isinstance(reason, str) or reason == "":
            raise InvalidAutonomyError("Les motifs de fusion sont illisibles.")


def _parse_action_value(action: str, value: str, line_number: int) -> AutonomyLevel:
    try:
        level = AutonomyLevel(value)
    except ValueError as exc:
        raise InvalidAutonomyError(
            f"Palier de politique inconnu ({line_number})."
        ) from exc
    try:
        _require_action_level(action, level)
    except InvalidAutonomyError as exc:
        raise InvalidAutonomyError(
            f"Palier refusé pour l'action {action} ({line_number})."
        ) from exc
    return level


def _require_action_level(action: str, level: AutonomyLevel) -> None:
    if action in _FLEXIBLE_ACTIONS:
        if level not in _A0_A1_OR_A2:
            raise InvalidAutonomyError(
                "Cette action n'accepte que les paliers A0, A1 et A2."
            )
        return
    if action == "merge":
        if level not in _MERGE_LEVELS:
            raise InvalidAutonomyError(
                "Cette action n'accepte que les paliers A0, A1, A2 et A3."
            )
        return
    if action == "deploy":
        if level not in _DEPLOY_LEVELS:
            raise InvalidAutonomyError(
                "Cette action n'accepte que les paliers A0, A2 et A3."
            )
        return
    if action == "mission_launch":
        if level not in _LAUNCH_LEVELS:
            raise InvalidAutonomyError(
                "Cette action n'accepte que les paliers A0 et A3."
            )
        return
    if level is not AutonomyLevel.A0:
        raise InvalidAutonomyError("Cette action n'accepte que le palier A0.")


def _require_tier_paths(paths: object) -> tuple[str, ...]:
    if not isinstance(paths, tuple):
        raise InvalidAutonomyError("Les chemins du diff sont illisibles.")
    cleaned: list[str] = []
    for path in paths:
        if not isinstance(path, str) or path.strip() == "" or "\x00" in path:
            raise InvalidAutonomyError("Les chemins du diff sont illisibles.")
        cleaned.append(_normal_path(path))
    return tuple(cleaned)


def _zone_reasons(paths: tuple[str, ...]) -> tuple[str, ...]:
    if not paths:
        return ()
    from brain_core.gouvernance_liste import load_governance_paths, path_is_governance

    listed = load_governance_paths()
    motifs = _load_zone_motifs(_docs_text("zones-diff.yml"))
    if motifs is None or listed is None or not listed:
        if any(_is_meta(path) for path in paths if path):
            return ("meta_gouvernance", "gouvernance")
        return ("gouvernance",)
    hits: set[str] = set()
    meta = False
    governance = False
    for path in paths:
        if path == "":
            governance = True
            continue
        if _is_meta(path) or _entry_meta(listed, path):
            meta = True
        if path_is_governance(path, listed):
            governance = True
        for name in _ZONE_NAMES:
            if any(_path_matches(path, motif) for motif in motifs[name]):
                hits.add(name)
    found: list[str] = []
    if meta:
        found.append("meta_gouvernance")
    for name in _ZONE_NAMES:
        if name in hits:
            found.append(name)
    if governance:
        found.append("gouvernance")
    return tuple(found)


def _docs_text(name: str) -> str | None:
    here = __file__.replace("\\", "/")
    marker = "/src/brain_core/autonomy/"
    index = here.rfind(marker)
    if index < 0:
        return None
    try:
        with open(here[:index] + "/docs/" + name, encoding="utf-8") as handle:
            return handle.read()
    except OSError:
        return None


def _load_zone_motifs(text: str | None) -> dict[str, tuple[str, ...]] | None:
    if not isinstance(text, str) or text.strip() == "":
        return None
    found: dict[str, list[str]] = {}
    zone: str | None = None
    opened = False
    for raw in text.splitlines():
        line = raw.split("#", 1)[0].rstrip()
        if line.strip() == "":
            continue
        if not opened:
            if line.strip() != "zones:":
                return None
            opened = True
            continue
        indent = len(line) - len(line.lstrip(" "))
        stripped = line.strip()
        if indent == 2 and stripped.endswith(":") and " " not in stripped:
            name = stripped[:-1]
            if name == "" or name in found or name == "gouvernance":
                return None
            found[name] = []
            zone = name
            continue
        if zone is None or indent != 4 or not stripped.startswith("- "):
            return None
        item = stripped[2:].strip().strip("'\"")
        if not _motif_readable(item):
            return None
        found[zone].append(item)
    if set(found) != set(_ZONE_NAMES) or any(not items for items in found.values()):
        return None
    return {key: tuple(value) for key, value in found.items()}


def _motif_readable(motif: str) -> bool:
    if motif == "" or "\x00" in motif or motif != motif.strip() or motif.startswith("/"):
        return False
    if motif.startswith("hunk:"):
        needle = motif[5:]
        return needle != "" and "*" not in needle and "/" not in needle
    if "*" in motif:
        return False
    body = motif[:-1] if motif.endswith("/") else motif
    if body == "" or body.startswith("/"):
        return False
    return all(part not in {"", ".", ".."} for part in body.split("/"))


def _path_matches(path: str, motif: str) -> bool:
    if motif.startswith("hunk:") or "*" in motif:
        return False
    if motif.endswith("/"):
        root = motif.rstrip("/")
        return path == root or path.startswith(root + "/")
    return path == motif


def _entry_meta(listed: tuple[str, ...], path: str) -> bool:
    for entry in listed:
        if not isinstance(entry, str):
            continue
        text = entry.replace("\\", "/").strip()
        base = _normal_path(text)
        if not _is_meta(text) and not (base != "" and _is_meta(base)):
            continue
        if text.endswith("/"):
            if path == base or path.startswith(base + "/"):
                return True
        elif path == base:
            return True
    return False


def _is_meta(path: str) -> bool:
    parts = [part for part in path.split("/") if part not in ("", ".")]
    if not parts:
        return False
    if parts[-1] in _META_NAMES or "autonomy" in parts:
        return True
    if path == _META_CI or path.startswith(_META_CI + "/"):
        return True
    if path == _META_FORGE or path.endswith("/" + _META_FORGE):
        return True
    return path == _META_G1 or path.startswith(_META_G1 + "/")


def _normal_path(path: str) -> str:
    parts: list[str] = []
    for part in path.replace("\\", "/").strip().split("/"):
        piece = part.strip()
        if piece in ("", "."):
            continue
        if piece == "..":
            if parts:
                parts.pop()
            continue
        parts.append(piece)
    return "/".join(parts)
