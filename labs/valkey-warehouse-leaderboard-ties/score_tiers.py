"""Top K distinct scores, limited to small, independently closed all-player boards."""
from dataclasses import astuple, dataclass
import json

from award import MAX_CANDIDATES, Rejected, Rule, preview
from filtered import valid_id, valid_score


@dataclass(frozen=True)
class TierRule:
    tenant: int
    activity: int
    period: int
    version: int
    expected: int
    tiers: int
    budget: int

    def __post_init__(self):
        if type(self.tiers) is not int or not 1 <= self.tiers <= MAX_CANDIDATES:
            raise ValueError("invalid number of score tiers")
        self.full_board()  # Rule validates the scope, budget and bounded size.

    @property
    def key(self):
        return self.full_board().key

    def full_board(self):
        # Set the read boundary to the entire approved population, never to tiers.
        return Rule(self.tenant, self.activity, self.period, self.version,
                    self.expected, self.expected, "ties", self.budget)

    @property
    def scope(self):
        return self.tenant, self.activity, self.period


@dataclass(frozen=True)
class TierApproval:
    rule: TierRule
    scores: tuple  # All rows, including non-winners, in score and numeric ID order.

    def payload(self):
        return json.dumps(["distinct-scores-v1", astuple(self)], separators=(",", ":"))

    def refresh(self, cmd):
        return review(cmd, self.rule, self.scores)

    def places(self):
        selected = []
        previous = None
        tier = 0
        for seat, (member, score) in enumerate(self.scores, 1):
            if score != previous:
                tier += 1
                if tier > self.rule.tiers:
                    break
                rank = seat  # Preserve the ledger's competition_rank semantics.
                previous = score
            selected.append((seat, member, score, rank))
        if len(selected) > self.rule.budget:
            raise Rejected("over budget")
        return tuple(selected)


def review(cmd, rule, manifest):
    """Compare the frozen ZSET with an independent list of (member, integer score)."""
    if not isinstance(manifest, (tuple, list)) or len(manifest) != rule.expected:
        raise Rejected("invalid manifest size")
    approved = {}
    for pair in manifest:
        if not isinstance(pair, (tuple, list)) or len(pair) != 2:
            raise Rejected("invalid manifest row")
        member, score = pair
        if not valid_id(member) or not valid_score(score) or member in approved:
            raise Rejected("invalid member or score")
        approved[member] = score
    rows = preview(cmd, rule.full_board()).candidates
    if dict(rows) != approved:
        raise Rejected("closed board differs from manifest")
    return TierApproval(rule, rows)
