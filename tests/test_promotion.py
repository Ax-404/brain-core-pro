"""Le passage de staging à la production liste chaque migration réversible."""

from __future__ import annotations

import re
import unittest
from pathlib import Path

from brain_core.persistence.migrations import load_migrations


ROOT = Path(__file__).resolve().parents[1]
RUNBOOK = ROOT / "docs" / "promotion.md"
ORCHESTRATEUR = ROOT / "docs" / "orchestrateur.md"
_PAIR = re.compile(r"\d{4}_[a-z0-9_]+")


class TestPromotionRunbook(unittest.TestCase):
    def test_runbook_lists_each_reversible_migration(self) -> None:
        loaded = load_migrations()
        text = RUNBOOK.read_text(encoding="utf-8")
        orchestrateur = ORCHESTRATEUR.read_text(encoding="utf-8")
        names = {f"{item.version}_{item.name}" for item in loaded}
        listed = set(_PAIR.findall(text))
        documented = listed | set(_PAIR.findall(orchestrateur))
        self.assertEqual(documented, names)
        self.assertLessEqual(listed, names)
        for item in loaded:
            self.assertTrue(item.up_sql.strip())
            self.assertTrue(item.down_sql.strip())
        self.assertIn("`docs/promotion.md`", orchestrateur)
