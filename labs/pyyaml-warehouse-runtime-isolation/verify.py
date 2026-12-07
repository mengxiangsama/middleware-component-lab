from copy import copy, deepcopy
from pathlib import Path

import yaml

CONFIG = Path(__file__).with_name("warehouses.yaml")


def get_config():
    return yaml.safe_load(CONFIG.read_text(encoding="utf-8"))


def tune_east(rule):
    # Applied only to a run-time east override, not persisted to the deployment file.
    rule["limits"]["units"] = 9
    rule["carriers"].append("overflow-east")


def observed(rules):
    return [(rules[k]["limits"]["units"], rules[k]["carriers"])
            for k in ["east", "west"]]


def main():
    print(f"PyYAML {yaml.__version__}")
    data = get_config()
    a = data["warehouses"]["east"]
    b = data["warehouses"]["west"]
    assert a is b is data["default"]
    tune_east(a)
    assert observed(data["warehouses"]) == [(9, ["regular", "overflow-east"])] * 2
    assert data["default"]["limits"]["units"] == 9
    print("direct update: east 9, west 9; default also changed")

    data = get_config()
    shallow = {zone: copy(rule) for zone, rule in data["warehouses"].items()}
    assert shallow["east"] is not shallow["west"]
    assert shallow["east"]["limits"] is shallow["west"]["limits"]
    tune_east(shallow["east"])
    assert observed(shallow) == [(9, ["regular", "overflow-east"])] * 2
    print("shallow per-zone copy: nested references still shared")

    data = get_config()
    single_copy = deepcopy(data)
    assert single_copy["warehouses"]["east"] is single_copy["warehouses"]["west"]
    tune_east(single_copy["warehouses"]["east"])
    assert observed(single_copy["warehouses"]) == [(9, ["regular", "overflow-east"])] * 2
    assert observed(data["warehouses"]) == [(15, ["regular"])] * 2
    print("whole-graph copy: source protected, runtime east and west still share")

    data = get_config()
    per_zone = {zone: deepcopy(rule) for zone, rule in data["warehouses"].items()}
    tune_east(per_zone["east"])
    assert observed(per_zone) == [(9, ["regular", "overflow-east"]), (15, ["regular"])]
    assert observed(data["warehouses"]) == [(15, ["regular"])] * 2
    assert data["default"] == {"limits": {"units": 15}, "carriers": ["regular"]}
    print("separate per-zone deep copies: east 9 with overflow, west 15 regular, default unchanged")
    print("PASS")


if __name__ == "__main__":
    main()
