from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import yaml

from quota import load_limits, load_picking_limits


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

    def test_tagged_mapping_cannot_replace_a_scalar(self):
        def reload_plan(body):
            self.path.write_text("warehouses: {" + body + ", west: 1}", encoding="utf-8")
            return load_picking_limits(self.path, capacities={"east": 12, "west": 30})

        active = reload_plan("east: 2")
        for body in ("east: !!int {=: 12, other: 2}",
                     "!!str {=: east, other: west}: 12",
                     "east: !!int {=: 12, =: 2}"):
            with self.subTest(body=body):
                with self.assertRaisesRegex(yaml.YAMLError, "expected a scalar node"):
                    active = reload_plan(body)
                self.assertEqual(active, {"east": 2, "west": 1})

        corrected = reload_plan("!!str east: !!int 9")
        self.assertEqual(corrected, {"east": 9, "west": 1})
        self.assertEqual(corrected, reload_plan("east: 9"))
        print("tagged mappings rejected=3; retained=2/1; corrected=9/1")

    def test_boolean_quota_does_not_pass_int_check(self):
        self.path.write_text("warehouses:\n  east: true\n", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "positive integer"):
            load_limits(self.path)

    def test_single_file_rejects_partial_or_oversized_plan_as_a_unit(self):
        capacities = {"east": 12, "west": 30}

        def reload_plan(text):
            self.path.write_text(text, encoding="utf-8")
            return load_picking_limits(self.path, capacities=capacities)

        def pick(plan):
            return tuple(min(40, plan[name]) for name in ("east", "west"))

        with self.assertRaisesRegex(ValueError, "warehouse set"):
            reload_plan("warehouses: {west: 30}")  # No usable plan on cold start.
        active = reload_plan("warehouses: {east: 12, west: 30}")
        in_flight = active
        for contents, reason in (
            ("west: 21", "warehouse set"),
            ("east: 9, west: 21, north: 1", "warehouse set"),
            ('"east ": 9, west: 21', "warehouse set"),
            ("east: 80, west: 21", "capacity for east"),
            ("east: 9, west: 31", "capacity for west"),
        ):
            with self.subTest(contents=contents):
                with self.assertRaisesRegex(ValueError, reason):
                    active = reload_plan("warehouses: {" + contents + "}")
                self.assertIs(active, in_flight)
                self.assertEqual(pick(active), (12, 30))

        corrected = "warehouses: {east: 9, west: 21}"
        active = reload_plan(corrected)
        self.assertEqual(pick(active), (9, 21))
        self.assertEqual(pick(in_flight), (12, 30))
        self.assertEqual(active, reload_plan(corrected))
        with self.assertRaises(TypeError):
            active["east"] = 80

    def test_capacity_plan_rejects_invalid_names_and_limits(self):
        for invalid in (None, {}, {"east": True}, {"east": 0}, {" ": 12}, {"east ": 12}):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                load_picking_limits(self.path, capacities=invalid)
