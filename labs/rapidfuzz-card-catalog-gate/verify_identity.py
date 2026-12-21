"""Synthetic seller titles and verified catalog snapshots, no marketplace access."""
from dataclasses import replace
from itertools import permutations
import unittest

from rapidfuzz import fuzz, utils

from verify import CATALOG, FAMILY, TITLE, build_catalog, candidates, resolve


GRADED = "card-image-psa10"
CARD = CATALOG[GRADED]
ALIAS = "旧版图鉴 异图 金标"
REVIEW = ("review", None)


def choose(catalog, title=TITLE):
    return resolve(FAMILY, title, "image", "PSA10", catalog=catalog)


class CatalogIdentity(unittest.TestCase):
    def test_cutoff_hides_second_id_but_not_the_conflict(self):
        rows = [*CATALOG.items(), ("legacy", replace(CARD, title=ALIAS))]
        catalog = build_catalog(rows)
        score = fuzz.token_set_ratio(TITLE, ALIAS, processor=utils.default_process)
        hits = candidates(FAMILY, TITLE, catalog=catalog)
        self.assertLess(score, 75)
        self.assertEqual([key for _, _, key in hits if catalog[key].grading == "PSA10"], [GRADED])
        self.assertEqual(choose(catalog), REVIEW)
        print(f"alias={score:.3f} qualified=1 exact=2 result=review")

    def test_renaming_alias_or_reordering_input_never_settles_a_conflict(self):
        count = 0
        for name in (ALIAS, "LHY insert slab", "", TITLE):
            for rows in permutations([*CATALOG.items(), ("legacy", replace(CARD, title=name))]):
                catalog = build_catalog(rows)
                self.assertEqual(choose(catalog), REVIEW)
                self.assertEqual(resolve(FAMILY, TITLE, "image", "raw", catalog=catalog),
                                 ("linked", "card-image-raw"))
                count += 1
        self.assertEqual(count, 480)
        print(f"orders_and_titles={count} graded=review raw=linked")

    def test_exact_id_cannot_borrow_a_different_grade_score(self):
        catalog = build_catalog([(GRADED, replace(CARD, title=ALIAS)),
                                 ("raw", CATALOG["card-image-raw"])])
        self.assertEqual([key for _, _, key in candidates(FAMILY, TITLE, catalog=catalog)], ["raw"])
        self.assertEqual(choose(catalog), REVIEW)
        self.assertEqual(choose(catalog, ALIAS), ("linked", GRADED))
        self.assertEqual(choose(catalog, "ZZZZZZZZZZ"), ("unmatched", None))

    def test_only_the_complete_identity_counts(self):
        others = [
            replace(CARD, family=replace(FAMILY, number="266")),
            replace(CARD, family=replace(FAMILY, season="2024-25")),
            replace(CARD, family=replace(FAMILY, card_set="Other")),
            replace(CARD, family=replace(FAMILY, player="Another")),
            replace(CARD, variant="base"),
            replace(CARD, grading="PSA9"),
        ]
        catalog = build_catalog([(GRADED, CARD), *[(str(i), c) for i, c in enumerate(others)]])
        self.assertEqual(choose(catalog), ("linked", GRADED))
        self.assertEqual(resolve(others[0].family, TITLE, "image", "PSA10", catalog=catalog),
                         ("linked", "0"))

    def test_duplicate_id_or_invalid_catalog_cannot_displace_previous_snapshot(self):
        for other in (CARD, replace(CARD, grading="raw")):
            with self.assertRaisesRegex(ValueError, "duplicate catalog ID"):
                build_catalog([(GRADED, CARD), (GRADED, other)])
        for invalid in (replace(CARD, family=replace(FAMILY, number=266)),
                        replace(CARD, grading=" "), replace(CARD, variant=None)):
            with self.assertRaisesRegex(ValueError, "incomplete structured identity"):
                build_catalog([(GRADED, CARD), ("second", invalid)])
        self.assertEqual(choose(CATALOG), ("linked", GRADED))

    def test_retry_uses_an_explicit_corrected_snapshot(self):
        rows = [*CATALOG.items(), ("legacy", replace(CARD, title=ALIAS))]
        old = build_catalog(rows)
        rows.pop()
        corrected = build_catalog(rows)
        with self.assertRaises(TypeError):
            old["legacy"] = CARD
        for _ in range(2):
            self.assertEqual(choose(old), REVIEW)
            self.assertEqual(choose(corrected), ("linked", GRADED))
        print("pinned=review corrected=linked:card-image-psa10")


if __name__ == "__main__":
    unittest.main(verbosity=2)
