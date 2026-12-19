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


def roster(minimum, eligible):
    if (not valid_score(minimum) or not isinstance(eligible, (list, tuple))
            or len(eligible) > MAX_CANDIDATES):
        raise Rejected("invalid manifest size or threshold")
    if not all(valid_id(member) for member in eligible) or len(set(eligible)) != len(eligible):
        raise Rejected("invalid eligibility manifest")
    return tuple(sorted(eligible))


def from_manifests(rule, minimum, scores, eligible):
    """Recompute the approved seats from trusted inputs, including during offline payout."""
    eligible = roster(minimum, eligible)
    if (not isinstance(scores, (list, tuple)) or len(scores) != rule.expected
            or len(scores) > MAX_CANDIDATES):
        raise Rejected("invalid manifest size or threshold")
    board = {}
    for row in scores:
        if not isinstance(row, (tuple, list)) or len(row) != 2:
            raise Rejected("invalid score manifest")
        member, score = row
        if not valid_id(member) or member in board or not valid_score(score):
            raise Rejected("invalid score manifest")
        board[member] = score
    rows = [(m, board[m]) for m in eligible if m in board and board[m] >= minimum]
    rows.sort(key=lambda row: (row[1], int(row[0])), reverse=True)
    if len(rows) > rule.k:
        cutoff = rows[rule.k - 1][1]
        rows = [row for row in rows if row[1] >= cutoff]
    return FilteredApproval(rule, tuple(rows), minimum, tuple(sorted(board.items())), eligible)


def review(cmd, rule, minimum, scores, eligible):
    """The live Redis intersection must exactly match the independent closed lists."""
    approved = from_manifests(rule, minimum, scores, eligible)
    prefix, names = keys(rule)
    args = [arg for member, score in approved.scores for arg in (member, str(score))]
    result = cmd("EVAL_RO", SCRIPT, "3", *names, prefix, str(len(approved.scores)),
                 str(len(approved.eligible)), *args, *approved.eligible)
    board = dict(approved.scores)
    expected = {member: str(board[member]) for member in approved.eligible if member in board}
    if (not isinstance(result, list) or len(result) != 2 * len(expected)
            or dict(zip(result[::2], result[1::2])) != expected):
        raise Rejected("intersection mismatch")
    return approved


# Restore only a completely absent version. A partial or conflicting version is
# evidence for investigation and must go through the same read-only checks.
RESTORE = """
if redis.call('EXISTS', unpack(KEYS)) ~= 0 then return 'present' end
local last = 2 + 2 * tonumber(ARGV[1])
redis.call('ZADD', KEYS[2], unpack(ARGV, 3, last))
if last < #ARGV then redis.call('SADD', KEYS[3], unpack(ARGV, last + 1)) end
redis.call('HSET', KEYS[1], 'scores', ARGV[1], 'eligible', ARGV[2])
return 'built'
"""


def prepare_filtered(cmd, expected):
    _, names = keys(expected.rule)
    args = [arg for member, score in expected.scores for arg in (str(score), member)]
    state = cmd("EVAL", RESTORE, "3", *names, str(len(expected.scores)),
                str(len(expected.eligible)), *args, *expected.eligible)
    if state not in ("present", "built"):
        raise Rejected("unexpected cache reply")
    return expected.refresh(cmd)
