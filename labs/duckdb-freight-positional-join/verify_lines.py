"""Check one frozen, single-currency carrier statement. All amounts are integer cents."""
import csv
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import duckdb

SQL = Path(__file__).with_name("billing_lines.sql").read_text(encoding="utf-8")
CONTROL = "account,waybill,warehouse,line_count,gross_cents,credit_cents"
LINES = "account,waybill,line_id,kind,fee,original_id,cents"


class Rejected(ValueError):
    pass


def stage(db, path, table):
    header = {"control": CONTROL, "raw_lines": LINES}[table]
    # Only the two fixed schemas below are used to build SQL. File paths are parameters.
    with path.open(encoding="utf-8", newline="") as stream:
        if next(csv.reader(stream), None) != header.split(","):
            raise Rejected(f"wrong header for {table}")
    columns = {field: "VARCHAR" for field in header.split(",")}
    db.execute(f"""CREATE TEMP TABLE {table} AS SELECT * FROM read_csv(
        ?, auto_detect=false, delim=',', header=true, columns={columns},
        strict_mode=true, ignore_errors=false)""", [str(path)])


def reconcile(control_file, detail_file):
    with duckdb.connect(config={"threads": 1}) as db:
        stage(db, Path(control_file), "control")
        stage(db, Path(detail_file), "raw_lines")
        db.execute(SQL)
        problems = db.sql("FROM issues ORDER BY reason, account, item").fetchall()
        rows = db.sql("FROM reconciled ORDER BY account, waybill").fetchall()
        if problems:
            if rows:
                raise RuntimeError("bad batch exposed partial results")
            raise Rejected(problems)
        return rows


TICKETS = """A,000042,east,5,700,500
A,42,east,2,300,300
B,000042,west,1,900,0
"""
DETAIL = """A,000042,C1,CREDIT,BASE,B1,300
A,000042,F1,CHARGE,FUEL,,100
A,42,X,CHARGE,BASE,,300
B,000042,B1,CHARGE,BASE,,900
A,000042,B1,CHARGE,BASE,,500
A,000042,F2,CHARGE,FUEL,,100
A,42,Y,CREDIT,BASE,X,300
A,000042,C2,CREDIT,BASE,B1,200
"""
REPLAY = """A,000042,F1,CHARGE,FUEL,,100
A,000042,C1,CREDIT,BASE,B1,300
"""
EXPECTED = [
    ("A", "000042", "east", 700, 500, 200),
    ("A", "42", "east", 300, 300, 0),
    ("B", "000042", "west", 900, 0, 900),
]


class BillingTest(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.control = Path(tmp.name) / "control.csv"
        self.lines = Path(tmp.name) / "lines.csv"

    def files(self, detail, tickets=TICKETS):
        self.control.write_text(CONTROL + "\n" + tickets, encoding="utf-8")
        self.lines.write_text(LINES + "\n" + detail, encoding="utf-8")
        return self.control, self.lines

    def reject(self, reason, detail, tickets=TICKETS):
        with self.assertRaises(Rejected) as bad:
            reconcile(*self.files(detail, tickets))
        problems = bad.exception.args[0]
        self.assertIn(reason, {row[0] for row in problems})
        return problems

    def test_replay_equal_fees_and_full_credit(self):
        files = self.files(DETAIL + REPLAY)
        with duckdb.connect() as db:
            stage(db, self.lines, "raw_lines")
            wrong = db.sql("""WITH totals AS (
                SELECT account, waybill, sum(signed_cents) AS raw_net,
                       sum(DISTINCT signed_cents) AS distinct_net
                FROM (SELECT *, IF(kind='CREDIT', -1, 1) * cents::BIGINT AS signed_cents
                      FROM raw_lines)
                GROUP BY account, waybill)
                SELECT sum(raw_net), sum(distinct_net) FROM totals""").fetchone()
        self.assertEqual(wrong, (900, 1000))
        result = reconcile(*files)
        self.assertEqual(result, EXPECTED)
        reversed_rows = "\n".join(reversed(DETAIL.splitlines())) + "\n"
        self.assertEqual(reconcile(*self.files(reversed_rows)), result)
        self.assertEqual(reconcile(*self.files((DETAIL + REPLAY) * 2)), result)
        print(f"CHECK raw={wrong[0]} distinct_amount={wrong[1]} net={sum(x[-1] for x in result)}")
        print("CHECK tickets", result)

    def test_conflict_then_corrected_batch(self):
        for extra in ("A,000042,F1,CHARGE,FUEL,,101\n", "A,42,F1,CHARGE,FUEL,,100\n",
                      "A,000042,F1,CREDIT,FUEL,F2,100\n"):
            self.reject("line_conflict", DETAIL + extra)
        repaired = reconcile(*self.files(DETAIL))
        self.assertEqual(repaired, EXPECTED)
        print(f"CHECK conflicting_id=blocked corrected={sum(x[-1] for x in repaired)}")

    def test_partial_credit_and_replayed_credit(self):
        partial = DETAIL.replace("A,000042,C2,CREDIT,BASE,B1,200\n", "") + REPLAY
        controls = TICKETS.replace("5,700,500", "4,700,300")
        rows = reconcile(*self.files(partial, controls))
        self.assertEqual(rows, [("A", "000042", "east", 700, 300, 400), *EXPECTED[1:]])
        print(f"CHECK partial_ticket={rows[0][-1]} credited_once={rows[0][-2]}")

    def test_credits_need_their_own_original_charge(self):
        for target in ("X", "C1", "F1", "absent"):
            issues = self.reject("bad_reference", DETAIL.replace("BASE,B1,200", f"BASE,{target},200"))
            self.assertEqual(issues, [("bad_reference", "A", "C2")])
        # This ID exists in the other account only, on the same waybill and fee.
        other = DETAIL.replace("B,000042,B1", "B,000042,B2")
        self.reject("bad_reference", other.replace("BASE,B1,200", "BASE,B2,200"))
        # Even a matching control total and positive ticket net cannot authorize 501 on 500.
        over = DETAIL.replace("BASE,B1,200", "BASE,B1,201")
        issues = self.reject("over_credit", over, TICKETS.replace("700,500", "700,501"))
        self.assertEqual(issues, [("over_credit", "A", "B1")])
        print("CHECK wrong_ticket/account/fee/missing/credit=blocked cumulative=501>500 blocked")

    def test_independent_control_even_when_net_is_unchanged(self):
        self.reject("ticket_mismatch", DETAIL.replace("A,000042,F2,CHARGE,FUEL,,100\n", ""))
        self.reject("ticket_mismatch", DETAIL + "A,123,Z,CHARGE,BASE,,1\n")
        self.reject("ticket_mismatch", DETAIL.replace("B,000042,B1,CHARGE,BASE,,900\n", ""))
        self.reject("duplicate_waybill", DETAIL, TICKETS + TICKETS.splitlines()[0] + "\n")
        self.reject("empty_batch", "", "")
        self.reject("ticket_mismatch", DETAIL, TICKETS.replace("5,700,500", "4,700,500"))
        self.reject("ticket_mismatch", DETAIL, TICKETS.replace("5,700,500", "5,701,501"))
        print("CHECK missing_line/unknown_ticket/missing_ticket/duplicate_ticket/empty/count/gross_credit=blocked")

    def test_line_identity_limit_of_ticket_controls(self):
        # A fabricated new ID replaces a missing equal-value fee. Ticket controls cannot tell.
        replaced = DETAIL.replace("F2,CHARGE", "F3,CHARGE")
        self.assertEqual(reconcile(*self.files(replaced)), EXPECTED)
        print("LIMIT substituted_same_amount_id=undetected")

    def test_reject_malformed_contract(self):
        for cents in ("", "100.0", "1e2", "-100", "0100", "0", "1000000000000000"):
            self.reject("invalid_line", DETAIL.replace("FUEL,,100", "FUEL,," + cents))
        for changed in ("F1,CHARGE,FUEL,X", "F1,CREDIT,FUEL,", "F1,CHARGE,OTHER,", ",CHARGE,FUEL,"):
            self.reject("invalid_line", DETAIL.replace("F1,CHARGE,FUEL,", changed))
        self.reject("invalid_control", DETAIL, TICKETS.replace("east", ""))
        self.files(DETAIL)
        self.lines.write_text(self.lines.read_text(encoding="utf-8").replace("cents", "dollars"),
                              encoding="utf-8")
        with self.assertRaisesRegex(Rejected, "wrong header"):
            reconcile(self.control, self.lines)
        with self.assertRaises(duckdb.InvalidInputException):
            reconcile(*self.files(DETAIL + "A,42,truncated\n"))


if __name__ == "__main__":
    print(f"DuckDB {duckdb.__version__}")
    unittest.main()
