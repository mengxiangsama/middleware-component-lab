import unittest
from itertools import combinations
from unittest.mock import patch

from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics.pairwise import linear_kernel

from rank_catalog import CatalogRanker, normalized
from verify_eval import CALIBRATION, HOLDOUT, REFERENCE, Row, assess


REF = (Row("card-box", "ＮＢＡ　收藏卡盒", "cards"), Row("toy", "机甲积木拼装套装", "toys"))
CAL = (Row("toy-probe", "机甲积木拼装套装限定", "toys"),)
LEAK = (Row("other-sku", "nba 收藏卡盒", "cards"),)
POLICIES = ((.24, .08), (.85, .08), (.95, .08))


class SplitTest(unittest.TestCase):
    def test_exact_match_would_count_as_correct_without_guard(self):
        ranker = CatalogRanker([(row.category, row.title) for row in REF])
        state, best, _ = ranker.preview(LEAK[0].title, minimum=.95)
        self.assertEqual((state, best.category, best.matched_title),
                         ("SUGGEST", "cards", REF[0].title))
        self.assertAlmostEqual(best.score, 1.0)
        with self.assertRaisesRegex(ValueError, "normalized exact title"):
            assess(REF, CAL, LEAK, POLICIES)

    def test_all_split_pairs_rejected_before_fit(self):
        names = ("reference", "calibration", "holdout")
        for left, right in combinations(range(3), 2):
            for title in ("nba 收藏卡盒", "  ＮbＡ\t 收藏卡盒  ", "ＮＢＡ　收藏卡盒"):
                with self.subTest(left=left, right=right, title=title):
                    groups = [REFERENCE, CALIBRATION, HOLDOUT]
                    groups[left] += (REF[0],)
                    groups[right] += (Row("changed-family", title, None),)
                    with patch("verify_eval.CatalogRanker") as fit:
                        with self.assertRaisesRegex(ValueError, "normalized exact title") as error:
                            assess(*groups, POLICIES)
                        self.assertIn(f"({names[left]}, {names[right]})", str(error.exception))
                        fit.assert_not_called()

    def test_same_family_different_title_and_missing_keys(self):
        with self.assertRaisesRegex(ValueError, "unlabeled reference"):
            assess(REF + (Row("unknown", "未知商品", None),), CAL, HOLDOUT, POLICIES)
        with self.assertRaisesRegex(ValueError, "empty evaluation split"):
            assess(REF, (), LEAK, POLICIES)
        for row, error in [(Row(" toy ", "拼装套装新款", "toys"), "family crosses"),
                           (Row(" ", "未知商品", None), "missing"),
                           (Row("different", "　 ", None), "missing")]:
            with self.subTest(row=row), self.assertRaisesRegex(ValueError, error):
                assess(REF, CAL, (row,), POLICIES)

    def test_different_title_can_still_have_a_perfect_score(self):
        unseen = (Row("new-sku", "ＮＢＡ 收藏卡盒礼装", "cards"),)
        # The new suffix contributes no known n-grams. Exact-title guards cannot infer kinship.
        ranker = CatalogRanker([(row.category, row.title) for row in REF])
        self.assertAlmostEqual(ranker.preview(unseen[0].title)[1].score, 1.0)
        _, policy, calibrated, tested = assess(REF, CAL, unseen, POLICIES)
        self.assertEqual(policy, (.95, .08))
        self.assertEqual((calibrated, tested), ((1, 0, 0), (1, 0, 0)))

    def test_normalization_preserves_distinct_model_numbers(self):
        self.assertEqual(normalized("ℌ 01"), "h 01")
        self.assertNotEqual(normalized("ＮＢＡ 01"), normalized("nba 1"))
        self.assertNotEqual(normalized("Maße"), normalized("MASSE"))

    def test_original_holdout_with_one_shot_inputs(self):
        # A one-shot input must be validated and scored on the same rows.
        result = assess(iter(REFERENCE), iter(CALIBRATION), iter(HOLDOUT), POLICIES)
        self.assertEqual(result, ((3, 1, 1), (.85, .08), (2, 0, 3), (1, 1, 2)))
        with self.assertRaisesRegex(ValueError, "no safe"):
            assess(REFERENCE, CALIBRATION, HOLDOUT, [(.24, .08)])

    def test_previous_vectorizer_scores_and_group_local_ambiguity(self):
        ranker = CatalogRanker([(row.category, row.title) for row in REF])
        old = TfidfVectorizer(analyzer="char", ngram_range=(2, 3), norm="l2")
        old_vectors = old.fit_transform(["NBA 收藏卡盒", "机甲积木拼装套装"])
        for title, previous_input in [("  ｎＢＡ\t收藏卡盒 ", "nBA 收藏卡盒"),
                                      ("ＮＢＡ 收藏卡礼盒", "NBA 收藏卡礼盒"),
                                      ("机甲积木拼装", "机甲积木拼装")]:
            scores = linear_kernel(old.transform([previous_input]), old_vectors)[0]
            _, first, second = ranker.preview(title)
            actual = {item.category: item.score for item in (first, second)}
            for row, score in zip(REF, scores):
                self.assertAlmostEqual(actual[row.category], score)
        ambiguous = CatalogRanker([("toys", "NBA 收藏卡盒"), ("cards", "ｎｂａ　收藏卡盒")])
        self.assertEqual(ambiguous.preview("Nba 收藏卡盒")[0], "REVIEW_AMBIGUOUS")
