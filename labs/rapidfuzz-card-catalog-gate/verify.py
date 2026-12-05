from dataclasses import dataclass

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


FAMILY = ListingIdentity("2025-26", "Stadium Series", "Lin Haoyu", "0266")
TITLE = "2025-26 Stadium Series Lin Haoyu 0266"
CATALOG = {
    "card-base-raw": CatalogCard(FAMILY, "base", "raw", TITLE + " base raw"),
    "card-image-raw": CatalogCard(FAMILY, "image", "raw", TITLE + " image variation raw"),
    "card-image-psa10": CatalogCard(FAMILY, "image", "PSA10", TITLE + " image variation PSA 10"),
    "card-elsewhere": CatalogCard(ListingIdentity("2025-26", "Stadium Series", "Lin Haoyu", "266"),
                                  "image", "raw", TITLE + " image variation different number"),
}


def candidates(family, searchable_title):
    choices = {key: card.title for key, card in CATALOG.items() if card.family == family}
    return process.extract(searchable_title, choices, scorer=fuzz.token_set_ratio,
                           processor=utils.default_process, limit=None, score_cutoff=75)


def resolve(family, searchable_title, variant=None, grading=None):
    hits = candidates(family, searchable_title)
    if not hits:
        return "unmatched", None
    # The tags below come from a verified structured source, not from textual similarity.
    if variant is None or grading is None:
        return "review", None
    exact = [key for _, _, key in hits
             if (CATALOG[key].variant, CATALOG[key].grading) == (variant, grading)]
    return ("linked", exact[0]) if len(exact) == 1 else ("review", None)


if __name__ == "__main__":
    hits = candidates(FAMILY, TITLE)
    assert {key: score for _, score, key in hits} == {
        "card-base-raw": 100, "card-image-raw": 100, "card-image-psa10": 100
    }, hits
    assert resolve(FAMILY, TITLE) == ("review", None)
    assert resolve(FAMILY, TITLE, "image", None) == ("review", None)
    assert resolve(FAMILY, TITLE, "image", "PSA10") == ("linked", "card-image-psa10")
    assert resolve(FAMILY, TITLE, "image", "raw") == ("linked", "card-image-raw")
    assert resolve(FAMILY, TITLE, "unknown", "raw") == ("review", None)
    wrong = ListingIdentity(FAMILY.season, FAMILY.card_set, FAMILY.player, "00266")
    assert resolve(wrong, TITLE, "image", "raw") == ("unmatched", None)
    print(f"RapidFuzz {rapidfuzz.__version__}: 3 candidate scores = 100; unresolved variant/grade remains in review")
    print("verified image + PSA10 maps only to graded series; leading-zero contract stays exact")
