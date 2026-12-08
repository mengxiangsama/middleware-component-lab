#!/usr/bin/env python3
"""Check repository scenario paths and annotated examples; not an AI/client test."""
import json
import re
import sys
from pathlib import Path
from urllib.parse import unquote, urlsplit

SKILL = Path(__file__).resolve().parents[1]
ROOT = SKILL.parents[1]
SCENARIOS = ROOT / "docs/scenarios"
INDEX = SCENARIOS / "README.md"
FIXTURES = SKILL / "references/catalog-cases.json"
TABLE_ROW = re.compile(r"^\|\s*([a-z][a-z0-9-]+)\s*\|\s*\[([^\]]+)\]\(([^)]+)\)\s*\|\s*([^|]+)\s*\|\s*$")
LINK = re.compile(r"\]\(([^()\s]+)\)")


def require(condition, message):
    if not condition:
        raise ValueError(message)


def internal_link(source, link):
    parsed = urlsplit(link)
    if parsed.scheme or parsed.netloc or not parsed.path:
        return None
    target = (source.parent / unquote(parsed.path)).resolve()
    require(target.is_relative_to(ROOT), f"{source.relative_to(ROOT)}: link escapes repository: {link}")
    require(target.exists(), f"{source.relative_to(ROOT)}: missing link: {link}")
    return target


def read_catalog():
    rows = {}
    for line in INDEX.read_text(encoding="utf-8").splitlines():
        row = TABLE_ROW.fullmatch(line)
        if not row:
            continue
        key, title, href, phrase = row.groups()
        require(key not in rows, f"duplicate scenario ID {key}")
        path = internal_link(INDEX, href)
        require(path == SCENARIOS / f"{key}.md", f"{key}: stable ID must match scenario filename")
        require(path.is_file(), f"{key}: scenario must be a file")
        rows[key] = (path, title, tuple(word.strip() for word in phrase.split("；") if word.strip()))
    expected = {p.stem for p in SCENARIOS.glob("*.md")} - {"README", "backlog"}
    require(set(rows) == expected, f"index coverage: unregistered={sorted(expected-set(rows))}, extra={sorted(set(rows)-expected)}")
    return rows


def check_files(rows):
    files = [ROOT/"README.md", INDEX, SCENARIOS/"backlog.md", SKILL/"references/routing.md"]
    for file in [*files, *(row[0] for row in rows.values())]:
        content = file.read_text(encoding="utf-8")
        for link in LINK.findall(content):
            if not link.startswith("#"):
                internal_link(file, link)


def annotated_hits(rows, cues):
    return {key for key, (_, _, phrases) in rows.items() if any(x in phrases for x in cues)}


def verify_cases(rows, cases):
    for case in cases:
        question = case["question"]
        cues = case["index_cues"]
        sources = case["scenarios"]
        evidence = case["evidence"]
        require(question and cues, "each fixture needs a prompt and annotated cues")
        hits = annotated_hits(rows, cues)
        require(hits == set(sources),
                f"{question}: expected {sources}, actual annotated candidates {sorted(hits)}")
        if not sources:
            require(not evidence, f"{question}: a catalog miss may not cite evidence")
        else:
            require(evidence, f"{question}: fixture must name at least one evidence file")
        nearby = case.get("nearby")
        if nearby is not None:
            require(not sources and not evidence, f"{question}: only a miss may name nearby scenarios")
            adjacent = annotated_hits(rows, nearby["index_cues"])
            require(adjacent and adjacent == set(nearby["scenarios"]),
                    f"{question}: nearby alternatives changed: {sorted(adjacent)}")
        for file in evidence:
            expected = (ROOT/file).resolve()
            require(expected.is_relative_to(ROOT/"labs") and expected.is_file(), f"{question}: missing lab evidence {file}")
            links = set()
            for scenario in sources:
                path = rows[scenario][0]
                for link in LINK.findall(path.read_text(encoding="utf-8")):
                    target = internal_link(path, link)
                    if target is not None:
                        links.add(target)
            require(expected in links, f"{question}: evidence is not linked from its selected scenarios: {file}")


def main():
    try:
        rows = read_catalog()
        check_files(rows)
        cases = json.loads(FIXTURES.read_text(encoding="utf-8"))
        verify_cases(rows, cases)
    except (OSError, KeyError, ValueError) as error:
        print(error, file=sys.stderr)
        return 1
    print(f"Verified {len(rows)} indexed scenarios and {len(cases)} annotated catalog cases; no client invocation.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
