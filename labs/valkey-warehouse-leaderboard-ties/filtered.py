"""Reviewed, bounded score and eligibility manifests for one closed award round."""
from dataclasses import astuple, dataclass
import json
from pathlib import Path
import re

from award import Approval, MAX_CANDIDATES, Rejected

SCRIPT = (Path(__file__).resolve().parents[1] / "redis-award-eligibility-intersection"
          / "eligible.lua").read_text()


def keys(rule):
    prefix = f"{{award:{rule.tenant}:{rule.activity}:{rule.period}}}:closed:v{rule.version}"
    return prefix, tuple(f"{prefix}:{name}" for name in ("sealed", "scores", "eligible"))


@dataclass(frozen=True)
class FilteredApproval(Approval):
    minimum: int
    scores: tuple
    eligible: tuple

    def payload(self):
        # Bind even non-winners and the threshold, not just the resulting seats.
        return json.dumps(["eligible-score-desc-id-desc-v1", astuple(self)], separators=(",", ":"))

    def refresh(self, cmd):
        return review(cmd, self.rule, self.minimum, self.scores, self.eligible)


def valid_id(member):
    return (isinstance(member, str) and re.fullmatch(r"[1-9][0-9]{0,19}", member)
            and int(member) < 2**64)


def valid_score(value):
    return type(value) is int and 0 <= value < 2**53


def review(cmd, rule, minimum, scores, eligible):
    """Use trusted closed lists, never a fresh copy of the Redis keys being checked."""
    if (not isinstance(scores, (list, tuple)) or not isinstance(eligible, (list, tuple))
            or not valid_score(minimum) or len(scores) != rule.expected
            or max(len(scores), len(eligible)) > MAX_CANDIDATES):
        raise Rejected("invalid manifest size or threshold")
    board = {}
    for row in scores:
        if not isinstance(row, (tuple, list)) or len(row) != 2:
            raise Rejected("invalid score manifest")
        member, score = row
        if not valid_id(member) or member in board or not valid_score(score):
            raise Rejected("invalid score manifest")
        board[member] = score
    if not all(valid_id(member) for member in eligible) or len(set(eligible)) != len(eligible):
        raise Rejected("invalid eligibility manifest")
    scores = tuple(sorted(board.items()))
    eligible = tuple(sorted(eligible))
    prefix, names = keys(rule)
    args = [arg for member, score in scores for arg in (member, str(score))]
    result = cmd("EVAL_RO", SCRIPT, "3", *names, prefix, str(len(scores)), str(len(eligible)),
                 *args, *eligible)
    expected = {member: str(board[member]) for member in eligible if member in board}
    if (not isinstance(result, list) or len(result) != 2 * len(expected)
            or dict(zip(result[::2], result[1::2])) != expected):
        raise Rejected("intersection mismatch")

    # Filter before looking for the Kth position. Keep the entire boundary group
    # so that Approval.places() can apply the reviewed tie and budget policy.
    rows = [(member, board[member]) for member in result[::2] if board[member] >= minimum]
    rows.sort(key=lambda row: (row[1], int(row[0])), reverse=True)
    if len(rows) > rule.k:
        cutoff = rows[rule.k - 1][1]
        rows = [row for row in rows if row[1] >= cutoff]
    return FilteredApproval(rule, tuple(rows), minimum, scores, eligible)
