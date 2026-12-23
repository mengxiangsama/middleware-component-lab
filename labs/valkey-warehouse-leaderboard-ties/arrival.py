"""Fixed seats: a tie goes to the member who reached the final score first."""
from dataclasses import astuple, dataclass
import json
import re

from award import Approval, MAX_CANDIDATES, Rejected, Rule, preview


POLICY = "first-to-final-score-v1"


def encode_arrival(rule):
    if rule.mode != "fixed":
        raise Rejected("first arrival requires fixed seats")
    return json.dumps({"type": POLICY, "rule": astuple(rule)}, separators=(",", ":"))


def ordered(candidates, standings):
    # The Redis boundary includes every tie. Apply the business order before slicing.
    reached = {member: seq for member, _, seq in standings}
    if any(member not in reached for member, _ in candidates):
        raise Rejected("unexpected candidate")
    return tuple(sorted(candidates, key=lambda row: (-row[1], reached[row[0]])))


@dataclass(frozen=True)
class ArrivalApproval(Approval):
    through: int
    standings: tuple  # (member, total, sequence reaching that total), including non-winners

    def payload(self):
        return json.dumps([POLICY, astuple(self)], separators=(",", ":"))

    def refresh(self, cmd):
        rows = preview(cmd, self.rule).candidates
        return ArrivalApproval(self.rule, ordered(rows, self.standings), self.through, self.standings)


def from_journal(scope, policy, raw_policy, through, scores, events):
    """Rebuild the order from the immutable journal, never from notification arrival time."""
    rule = Rule(*policy["rule"])
    if rule.scope != scope or encode_arrival(rule) != raw_policy:
        raise Rejected("invalid arrival policy")
    if type(through) is not int or through != len(events) or through < 1:
        raise Rejected("sequence mismatch")
    totals = {}
    last = {}
    for expected, (seq, member, points) in enumerate(events, 1):
        if seq != expected:
            raise Rejected("sequence mismatch")
        if (not isinstance(member, str) or not re.fullmatch(r"[1-9][0-9]{0,19}", member)
                or int(member) >= 2**64 or type(points) is not int or points <= 0):
            raise Rejected("invalid arrival event")
        totals[member] = totals.get(member, 0) + points
        if totals[member] >= 2**53:
            raise Rejected("score overflow")
        # Strictly positive increments make the last event the first hit of the final total.
        last[member] = seq
    canonical = tuple(sorted(totals.items(), key=lambda row: (row[1], int(row[0])), reverse=True))
    if (len(totals) != rule.expected or len(totals) > MAX_CANDIDATES
            or canonical != scores):
        raise Rejected("journal differs from closure")
    standings = tuple((member, total, last[member]) for member, total in canonical)
    floor = canonical[min(len(canonical), rule.k) - 1][1]
    candidates = tuple(pair for pair in canonical if pair[1] >= floor)
    return ArrivalApproval(rule, ordered(candidates, standings), through, standings)
