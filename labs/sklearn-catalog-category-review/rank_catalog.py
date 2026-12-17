from dataclasses import dataclass
from unicodedata import normalize

from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics.pairwise import linear_kernel


def normalized(name: str) -> str:
    # Match the previous TF-IDF preprocessor (str.lower, not casefold).
    return " ".join(normalize("NFKC", name).split()).lower()


@dataclass(frozen=True)
class Candidate:
    category: str
    matched_title: str
    score: float


class CatalogRanker:
    def __init__(self, examples: list[tuple[str, str]]):
        self.examples = tuple(examples)
        if len({category for category, _ in self.examples}) < 2:
            raise ValueError("need at least two categories")
        self.vectorizer = TfidfVectorizer(
            analyzer="char", ngram_range=(2, 3), norm="l2", preprocessor=normalized, lowercase=False
        )
        self.vectors = self.vectorizer.fit_transform([title for _, title in self.examples])

    def preview(self, title: str, *, minimum=0.24, margin=0.08):
        query = self.vectorizer.transform([title])
        best_by_category = {}
        for (category, exemplar), score in zip(self.examples, linear_kernel(query, self.vectors)[0]):
            candidate = Candidate(category, exemplar, float(score))
            previous = best_by_category.get(category)
            if previous is None or (-candidate.score, exemplar) < (-previous.score, previous.matched_title):
                best_by_category[category] = candidate
        best, runner_up = sorted(best_by_category.values(), key=lambda x: (-x.score, x.category))[:2]
        if best.score < minimum:
            return "REVIEW_LOW_SIMILARITY", best, runner_up
        if best.score - runner_up.score < margin:
            return "REVIEW_AMBIGUOUS", best, runner_up
        return "SUGGEST", best, runner_up
