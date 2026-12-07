"""Le formulaire de brief charge trois champs obligatoires."""

from __future__ import annotations

import unittest
from pathlib import Path

import yaml

_TEMPLATE = Path(__file__).resolve().parents[1] / ".github" / "ISSUE_TEMPLATE" / "brief.yml"
_IDS = ("objectif", "fini-quand", "jamais")
_LABELS = ("OBJECTIF", "FINI QUAND", "JAMAIS")


class BriefTemplateTest(unittest.TestCase):
    def test_three_required_fields(self) -> None:
        loaded = yaml.safe_load(_TEMPLATE.read_text(encoding="utf-8"))
        body = loaded["body"]
        self.assertTrue(body)
        self.assertTrue(all("type" in item for item in body))
        self.assertEqual(tuple(item["id"] for item in body), _IDS)
        self.assertEqual(tuple(item["attributes"]["label"] for item in body), _LABELS)
        self.assertTrue(all(item["validations"]["required"] is True for item in body))


if __name__ == "__main__":
    unittest.main()
