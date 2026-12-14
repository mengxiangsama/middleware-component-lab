from pathlib import Path
import re

import yaml
from yaml.constructor import ConstructorError


class StrictConfigLoader(yaml.SafeLoader):
    """Small config subset: string keys, no aliases, no implicit merge."""

    def compose_node(self, parent, index):
        if self.check_event(yaml.AliasEvent):
            event = self.peek_event()
            raise ConstructorError(None, None, "aliases not allowed", event.start_mark)
        return super().compose_node(parent, index)

    def construct_mapping(self, node, deep=False):
        if not isinstance(node, yaml.MappingNode):
            return super().construct_mapping(node, deep)
        result = {}
        for key_node, value_node in node.value:
            if key_node.tag == "tag:yaml.org,2002:merge":
                raise ConstructorError("while reading config", node.start_mark,
                                       "merge keys not allowed", key_node.start_mark)
            key = self.construct_object(key_node, deep=deep)
            if type(key) is not str:
                raise ConstructorError("while reading config", node.start_mark,
                                       "mapping key must be a string", key_node.start_mark)
            if key in result:
                raise ConstructorError("while reading config", node.start_mark,
                                       f"duplicate key {key!r}", key_node.start_mark)
            result[key] = self.construct_object(value_node, deep=deep)
        return result


def _decimal(loader, node):
    value = loader.construct_scalar(node)
    if not re.fullmatch(r"0|[1-9][0-9]*", value):
        raise ValueError("expected decimal digits without leading zeros")
    return int(value, 10)


# Restrict this loader only. PyYAML otherwise interprets 1:20 as 80 and 012 as 10.
StrictConfigLoader.add_constructor("tag:yaml.org,2002:int", _decimal)


def load_limits(path: Path) -> dict[str, int]:
    return parse_limits(path.read_text(encoding="utf-8"))


def parse_limits(text: str) -> dict[str, int]:
    raw = yaml.load(text, Loader=StrictConfigLoader)
    if not isinstance(raw, dict) or set(raw) != {"warehouses"}:
        raise ValueError("expected warehouses config")
    warehouses = raw["warehouses"]
    if not isinstance(warehouses, dict) or not warehouses:
        raise ValueError("expected at least one warehouse")
    if any(type(value) is not int or value < 1 for value in warehouses.values()):
        raise ValueError("warehouse quota must be a positive integer")
    return warehouses
