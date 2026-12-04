import unittest
from rank_catalog import CatalogRanker

EXAMPLES = [
    ("cards", "球星签名收藏卡盒"),
    ("cards", "篮球球星限量签名卡"),
    ("cards", "收藏补充包"),
    ("toys", "机甲积木模型套装"),
    ("toys", "潮玩积木拼装配件"),
    ("toys", "收藏补充包"),
    ("beauty", "保湿面霜旅行装"),
    ("beauty", "补水保湿精华液"),
]


class CatalogReviewTest(unittest.TestCase):
    def setUp(self):
        self.ranker = CatalogRanker(EXAMPLES)

    def test_high_match_previews_category_and_real_exemplar(self):
        state, best, other = self.ranker.preview("球星签名收藏卡")
        self.assertEqual((state, best.category, best.matched_title),
                         ("SUGGEST", "cards", "球星签名收藏卡盒"))
        self.assertGreater(best.score - other.score, 0.08)

    def test_unfamiliar_title_requests_review(self):
        state, best, _ = self.ranker.preview("服务器连接超时")
        self.assertEqual(state, "REVIEW_LOW_SIMILARITY")
        self.assertEqual(best.score, 0.0)

    def test_high_similarity_does_not_overrule_ambiguous_category(self):
        state, best, other = self.ranker.preview("收藏补充包")
        self.assertEqual(state, "REVIEW_AMBIGUOUS")
        self.assertEqual({best.category, other.category}, {"cards", "toys"})
        self.assertAlmostEqual(best.score, 1.0)
        self.assertAlmostEqual(other.score, 1.0)
