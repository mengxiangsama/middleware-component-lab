from dataclasses import dataclass
from types import MappingProxyType

import rapidfuzz
from rapidfuzz import fuzz, process, utils


@dataclass(frozen=True)
class ListingIdentity:
    season: str
    card_set: str
    player: str
    number: str


@dataclass(frozen=True)
class CatalogCard:
    family: ListingIdentity
    variant: str
    grading: str
    title: str


def build_catalog(rows):
    """Materialize the entire trusted catalog revision before serving lookups."""
    by_id = {}
    for key, card in rows:
        if not isinstance(key, str) or not key.strip() or key != key.strip():
            raise ValueError("invalid catalog ID")
        if key in by_id:
            raise ValueError("duplicate catalog ID")
        if not isinstance(card, CatalogCard) or not isinstance(card.family, ListingIdentity):
            raise ValueError("invalid catalog record")
        family = card.family
        fields = (family.season, family.card_set, family.player, family.number,
                  card.variant, card.grading)
        if any(not isinstance(v, str) or not v.strip() or v != v.strip() for v in fields):
            raise ValueError("incomplete structured identity")
        if not isinstance(card.title, str):
            raise ValueError("invalid catalog title")
        by_id[key] = card
    return MappingProxyType(by_id)


FAMILY = ListingIdentity("2025-26", "Stadium Series", "Lin Haoyu", "0266")
TITLE = "2025-26 Stadium Series Lin Haoyu 0266"
CATALOG = build_catalog([
    ("card-base-raw", CatalogCard(FAMILY, "base", "raw", TITLE + " base raw")),
    ("card-image-raw", CatalogCard(FAMILY, "image", "raw", TITLE + " image variation raw")),
    ("card-image-psa10", CatalogCard(FAMILY, "image", "PSA10", TITLE + " image variation PSA 10")),
    ("card-elsewhere", CatalogCard(ListingIdentity("2025-26", "Stadium Series", "Lin Haoyu", "266"),
                                   "image", "raw", TITLE + " image variation different number")),
])


def _group(catalog, family):
    return {key: card for key, card in catalog.items() if card.family == family}


def _rank(group, searchable_title):
    choices = {key: card.title for key, card in group.items()}
    return process.extract(searchable_title, choices, scorer=fuzz.token_set_ratio,
                           processor=utils.default_process, limit=None, score_cutoff=75)


def candidates(family, searchable_title, *, catalog=CATALOG):
    return _rank(_group(catalog, family), searchable_title)


def resolve(family, searchable_title, variant=None, grading=None, *, catalog=CATALOG):
    """Only a unique verified identity can be linked, and its own title must qualify."""
    group = _group(catalog, family)
    hits = _rank(group, searchable_title)
    if not hits:
        return "unmatched", None
    if variant is None or grading is None:
        return "review", None
    # A second ID may have a translated, abbreviated or empty title below the cutoff.
    exact = [key for key, card in group.items()
             if (card.variant, card.grading) == (variant, grading)]
    if len(exact) != 1 or not any(key == exact[0] for _, _, key in hits):
        return "review", None
    return "linked", exact[0]


def check(actual, expected):
    if actual != expected:
        raise AssertionError(f"expected {expected!r}, got {actual!r}")


if __name__ == "__main__":
    hits = candidates(FAMILY, TITLE)
    check({key: score for _, score, key in hits}, {
        "card-base-raw": 100, "card-image-raw": 100, "card-image-psa10": 100
    })
    check(resolve(FAMILY, TITLE), ("review", None))
    check(resolve(FAMILY, TITLE, "image", None), ("review", None))
    check(resolve(FAMILY, TITLE, "image", "PSA10"), ("linked", "card-image-psa10"))
    check(resolve(FAMILY, TITLE, "image", "raw"), ("linked", "card-image-raw"))
    check(resolve(FAMILY, TITLE, "unknown", "raw"), ("review", None))
    wrong = ListingIdentity(FAMILY.season, FAMILY.card_set, FAMILY.player, "00266")
    check(resolve(wrong, TITLE, "image", "raw"), ("unmatched", None))
    print(f"RapidFuzz {rapidfuzz.__version__}: 3 candidate scores = 100; unresolved variant/grade remains in review")
    print("verified image + PSA10 maps only to graded series; leading-zero contract stays exact")
