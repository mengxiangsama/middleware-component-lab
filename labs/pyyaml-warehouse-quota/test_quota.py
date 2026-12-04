from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import yaml

from quota import load_limits


class WarehouseQuotaTest(unittest.TestCase):
    def setUp(self):
        d = TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.path = Path(d.name) / "quota.yaml"
        self.path.write_text("warehouses:\n  east: 2\n  west: 1\n", encoding="utf-8")

    def test_good_config_and_nested_duplicate_rejected(self):
        active = load_limits(self.path)
        bad = "warehouses:\n  east: 2\n  east: 50\n  west: 1\n"
        self.path.write_text(bad, encoding="utf-8")
        self.assertEqual(yaml.safe_load(bad)["warehouses"]["east"], 50)
        with self.assertRaisesRegex(yaml.YAMLError, "duplicate key 'east'") as caught:
            active = load_limits(self.path)
        self.assertEqual(caught.exception.problem_mark.line + 1, 3)
        self.assertEqual(active, {"east": 2, "west": 1})

    def test_unquoted_keyword_key_is_not_a_warehouse_id(self):
        self.path.write_text("warehouses:\n  on: 2\n", encoding="utf-8")
        with self.assertRaisesRegex(yaml.YAMLError, "mapping key must be a string"):
            load_limits(self.path)
        self.path.write_text('warehouses:\n  "on": 2\n', encoding="utf-8")
        self.assertEqual(load_limits(self.path), {"on": 2})

    def test_alias_and_implicit_merge_not_supported(self):
        for source, reason in (
            ("warehouses:\n  east: &q 2\n  west: *q\n", "aliases not allowed"),
            ("warehouses:\n  <<: {east: 2}\n", "merge keys not allowed"),
        ):
            self.path.write_text(source, encoding="utf-8")
            with self.assertRaisesRegex(yaml.YAMLError, reason):
                load_limits(self.path)

    def test_boolean_quota_does_not_pass_int_check(self):
        self.path.write_text("warehouses:\n  east: true\n", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "positive integer"):
            load_limits(self.path)
