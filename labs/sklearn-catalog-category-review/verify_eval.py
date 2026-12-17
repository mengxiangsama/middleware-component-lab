"""Evaluate title suggestions separately from manual review, without auto-publishing."""
from dataclasses import dataclass
from itertools import combinations

from rank_catalog import CatalogRanker, normalized


@dataclass(frozen=True)
class Row:
    family: str
    title: str
    category: str | None  # None means catalog operator must review.


def validate_splits(reference, calibration, holdout):
    for left, right in combinations((reference, calibration, holdout), 2):
        if {r.family for r in left} & {r.family for r in right}:
            raise ValueError("product family crosses splits")
        if {normalized(r.title) for r in left} & {normalized(r.title) for r in right}:
            raise ValueError("normalized exact title crosses splits")


def evaluate(ranker, rows, minimum, margin):
    correct = unsafe = review = 0
    for row in rows:
        state, best, _ = ranker.preview(row.title, minimum=minimum, margin=margin)
        if state != "SUGGEST":
            review += 1
        elif row.category is None or best.category != row.category:
            unsafe += 1
        else:
            correct += 1
    return correct, unsafe, review


def choose(ranker, rows, policies):
    passing = []
    for minimum, margin in policies:
        correct, unsafe, _ = evaluate(ranker, rows, minimum, margin)
        if not unsafe:
            passing.append((-correct, -minimum, -margin))
    if not passing:
        return None
    _, minimum, margin = min(passing)
    return -minimum, -margin


REFERENCE = (
    Row("cards-blue", "球星签名收藏卡盒", "cards"),
    Row("cards-club", "篮球球星限量签名卡", "cards"),
    Row("cards-pack", "收藏补充包", "cards"),
    Row("toys-robot", "机甲积木模型套装", "toys"),
    Row("toys-parts", "潮玩积木拼装配件", "toys"),
    Row("toys-pack", "收藏补充包", "toys"),
    Row("beauty-cream", "保湿面霜旅行装", "beauty"),
    Row("beauty-serum", "补水保湿精华液", "beauty"),
)
CALIBRATION = (
    Row("cards-display", "球星签名收藏卡", "cards"),
    Row("toys-commemorative", "机甲积木模型纪念套装", "toys"),
    Row("beauty-dealer", "保湿面霜小样", "beauty"),
    Row("storage-cal", "机甲积木模型收纳袋", None),
    Row("independent-pack", "收藏补充包限定款", None),
)
HOLDOUT = (
    Row("cards-anniversary", "篮球球星限量签名卡珍藏版", "cards"),
    Row("bag-holdout", "机甲积木模型套装收纳袋", None),
    Row("beauty-moisturizer", "护肤保湿面霜", "beauty"),
    Row("ad-holdout", "服务器连接超时", None),
)


def main():
    validate_splits(REFERENCE, CALIBRATION, HOLDOUT)
    for leak in (Row("cards-blue", "球星签名藏品", "cards"),
                 Row("another-family", "  球星签名收藏卡盒  ", "cards")):
        try:
            validate_splits(REFERENCE, CALIBRATION + (leak,), HOLDOUT)
        except ValueError:
            pass
        else:
            raise AssertionError("leakage not refused")
    ranker = CatalogRanker([(r.category, r.title) for r in REFERENCE])
    default = evaluate(ranker, CALIBRATION, .24, .08)
    assert default == (3, 1, 1), default
    policy = choose(ranker, CALIBRATION, [(0.24, 0.08), (0.85, 0.08), (0.95, 0.08)])
    assert policy == (0.85, 0.08), policy
    calibrated = evaluate(ranker, CALIBRATION, *policy)
    assert calibrated == (2, 0, 3), calibrated
    tested = evaluate(ranker, HOLDOUT, *policy)
    assert tested == (1, 1, 2), tested
    # Policy for this demo, not a statistical production threshold.
    assert not (tested[1] == 0 and tested[0] > 0), "the rollout gate should stay closed"
    print("reference/calibration/holdout family and normalized-title leaks rejected")
    print("correct, unsafe, review: calibration default", default, "fixed policy", policy, calibrated)
    print("independent holdout", tested, "=> no rollout; keep manual-only, do not retune on holdout")


if __name__ == "__main__":
    main()
