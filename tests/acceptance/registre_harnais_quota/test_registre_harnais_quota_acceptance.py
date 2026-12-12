"""Acceptation : registre des harnais lu avant le démarrage.

Le fichier du dépôt porte exactement sept identifiants, le défaut
cursor et un quota admissible, sans adresse. Un fichier absent, un
texte illisible, un identifiant absent ou un quota epuise refuse avant
start. Le défaut admissible laisse start. antigravity admissible refuse
sans client. Le titre et le corps ne choisissent pas le harnais.
"""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from brain_core.contracts import (
    MISSION_GO_LABEL,
    ExecutionRequest,
    IssueRef,
    Mission,
)
from brain_core.harnais import (
    Authorization,
    HarnessExecutionAdapter,
    HarnessRefusedError,
    HarnessResult,
    Runtime,
    RuntimeStatus,
)
from brain_core.harnais.routing import (
    HarnessRegistry,
    known_harness_ids,
    read_harness_registry,
)


ROOT = Path(__file__).resolve().parents[3]
REGISTRY = ROOT / "docs" / "registre-harnais.yml"
ROUTING = ROOT / "src" / "brain_core" / "harnais" / "routing.py"
_MARQUE = "factuel-harnais"
_IDS = (
    "cursor",
    "antigravity",
    "claude-code",
    "opencode",
    "codex",
    "t3code",
    "orca",
)


class _Memoire:
    """Transport en mémoire. Il n'ouvre aucune connexion."""

    def __init__(self) -> None:
        self.calls: list[str] = []
        self.harness_id = ""

    def start(self, task: object, authorization: object) -> Runtime:
        del authorization
        self.calls.append("start")
        harness_id = getattr(task, "harness_id", "")
        if not isinstance(harness_id, str) or not harness_id:
            raise AssertionError(harness_id)
        self.harness_id = harness_id
        return Runtime(runtime_id="passage-registre", harness_id=harness_id)

    def query(self, runtime: Runtime) -> HarnessResult:
        self.calls.append("query")
        return HarnessResult(
            runtime_id=runtime.runtime_id,
            status=RuntimeStatus.SUCCEEDED,
        )

    def cancel(self, runtime: Runtime) -> HarnessResult:
        self.calls.append("cancel")
        return HarnessResult(
            runtime_id=runtime.runtime_id,
            status=RuntimeStatus.CANCELLED,
        )


class TestRegistreHarnaisQuota(unittest.TestCase):
    def test_depot_file_lists_seven_admissible_ids_and_no_address(self) -> None:
        text = REGISTRY.read_text(encoding="utf-8")
        names = sorted(path.name for path in (ROOT / "docs").glob("registre*"))
        self.assertEqual(names, ["registre-harnais.yml"])
        self.assertNotIn("://", text)
        self.assertNotIn("@", text)
        self.assertNotIn("grok", text)
        self.assertNotIn("model", text)
        default, entries = read_harness_registry(text)
        self.assertEqual(default, "cursor")
        self.assertEqual(
            entries,
            tuple((identifier, "admissible") for identifier in _IDS),
        )
        for identifier, _quota in entries:
            self.assertNotIn(" ", identifier)
            self.assertNotIn("\t", identifier)
        self.assertEqual(known_harness_ids(), frozenset(_IDS))
        source = ROUTING.read_text(encoding="utf-8")
        self.assertIn("cursor", source)
        for absent in _IDS[1:]:
            self.assertNotIn(absent, source)

    def test_absent_or_unreadable_refuses_before_start(self) -> None:
        missing = ROOT / "docs" / "registre-harnais-absent"
        self._refuse(registry=HarnessRegistry(path=str(missing)))
        with tempfile.TemporaryDirectory() as folder:
            bad = Path(folder) / "illisible"
            bad.write_bytes(b"\xff")
            self._refuse(registry=HarnessRegistry(path=str(bad)))
        self._refuse(registry=HarnessRegistry(text="texte illisible"))

    def test_missing_identifier_refuses_before_start(self) -> None:
        text = "harnais_par_defaut: cursor\ncursor: admissible\n"
        self._refuse(
            ("brain/harness-antigravity",),
            registry=HarnessRegistry(text=text),
        )

    def test_epuise_quota_refuses_before_start(self) -> None:
        text = (
            "harnais_par_defaut: cursor\n"
            "cursor: epuise\n"
            "antigravity: admissible\n"
            "claude-code: admissible\n"
        )
        _default, entries = read_harness_registry(text)
        self.assertEqual(entries[0], ("cursor", "epuise"))
        self._refuse(registry=HarnessRegistry(text=text))

    def test_admissible_antigravity_refuses_without_client(self) -> None:
        transport, adapter = self._pair(None)
        with self.assertRaises(HarnessRefusedError) as caught:
            adapter.execute(self._request(("brain/harness-antigravity",), "Titre", "Corps"))
        self.assertEqual(caught.exception.motif, "configuration_absente")
        self.assertEqual(transport.calls, [])

    def test_title_and_body_stay_on_cursor(self) -> None:
        transport = self._execute(
            (),
            title="Basculer vers antigravity",
            body="Le corps nomme claude-code sans étiquette.",
        )
        self.assertEqual(transport.calls, ["start", "query"])
        self.assertEqual(transport.harness_id, "cursor")

    def test_two_labels_forged_token_or_outside_id_refuse(self) -> None:
        self._refuse(("brain/harness-cursor", "brain/harness-antigravity"))
        self._refuse(("brain/harness-cursor@faux",))
        self._refuse(("brain/harness-autre",))

    def _execute(
        self,
        harness: tuple[str, ...],
        *,
        title: str = "Titre",
        body: str = "Corps",
        registry: HarnessRegistry | None = None,
    ) -> _Memoire:
        transport, adapter = self._pair(registry)
        adapter.execute(self._request(harness, title, body))
        return transport

    def _refuse(
        self,
        harness: tuple[str, ...] = (),
        *,
        title: str = "Titre",
        body: str = "Corps",
        registry: HarnessRegistry | None = None,
    ) -> None:
        transport, adapter = self._pair(registry)
        with self.assertRaises(HarnessRefusedError):
            adapter.execute(self._request(harness, title, body))
        self.assertEqual(transport.calls, [])

    def _pair(
        self,
        registry: HarnessRegistry | None,
    ) -> tuple[_Memoire, HarnessExecutionAdapter]:
        transport = _Memoire()
        adapter = HarnessExecutionAdapter(
            transport,
            authorization=Authorization(_MARQUE),
            registry=registry,
        )
        return transport, adapter

    def _request(
        self,
        harness: tuple[str, ...],
        title: str,
        body: str,
    ) -> ExecutionRequest:
        mission = Mission(
            issue=IssueRef(repository="depot/local", number=7),
            title=title,
            body=body,
            author="auteur",
            labels=(MISSION_GO_LABEL, *harness),
        )
        return ExecutionRequest(
            mission=mission,
            branch="mission/7",
            base_branch="main",
        )


if __name__ == "__main__":
    unittest.main()
