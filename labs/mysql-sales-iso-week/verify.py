"""Exercise MySQL 8.0 against an isolated, disposable loopback instance."""
from pathlib import Path
import subprocess
import sys

LAB = Path(__file__).resolve().parent
SETUP = """
SET @week_start='2026-12-28';
SET @lo=TIMESTAMPDIFF(SECOND,'1970-01-01','2026-12-27 16:00:00')*1000;
SET @hi=@lo+604800000;
CREATE TEMPORARY TABLE expected_source(source VARCHAR(12) PRIMARY KEY);
CREATE TEMPORARY TABLE day_seal(
    business_day DATE, source VARCHAR(12),
    status ENUM('PENDING','SEALED','SEALED_EMPTY') NOT NULL,
    PRIMARY KEY(business_day, source)
);
CREATE TEMPORARY TABLE payment(
    payment_id INT PRIMARY KEY, buyer_id INT NOT NULL, paid_ms BIGINT NOT NULL,
    amount_minor BIGINT NOT NULL, KEY payment_time(paid_ms)
);
INSERT INTO expected_source VALUES ('mall'),('cash');
INSERT INTO day_seal
WITH RECURSIVE days(d) AS (
    SELECT CAST('2026-12-28' AS DATE)
    UNION ALL SELECT d+INTERVAL 1 DAY FROM days WHERE d<'2027-01-03'
)
SELECT d,source, CASE WHEN d='2027-01-02' AND source='cash' THEN 'PENDING'
                     ELSE 'SEALED' END
FROM days CROSS JOIN expected_source;
INSERT INTO payment VALUES
    (1,11,@lo-1,9000),
    (2,21,@lo,100),
    (3,22,@lo+3*86400000,200),
    (4,21,@lo+4*86400000,300),
    (5,23,@hi-1,400),
    (6,24,@hi,8000);
SELECT DATE_FORMAT('2026-12-31','%Y-%v'), DATE_FORMAT('2027-01-01','%Y-%v'),
       YEARWEEK('2026-12-31',3), YEARWEEK('2027-01-01',3);
SELECT SUM(day_buyers)
FROM (
    SELECT (paid_ms-@lo) DIV 86400000 AS day_index, COUNT(DISTINCT buyer_id) AS day_buyers
    FROM payment WHERE paid_ms>=@lo AND paid_ms<@hi GROUP BY day_index
) days;
"""


def main(args):
    if not __debug__:
        raise SystemExit("enable Python assertions")
    if len(args) != 2 or not args[1].isdigit() or not 1024 <= int(args[1]) <= 65535:
        raise SystemExit("usage: verify.py MYSQL_CLIENT DISPOSABLE_LOOPBACK_PORT")
    client, port = args
    weekly = (LAB / "weekly.sql").read_text()
    sql = ("SELECT VERSION(); SET time_zone='+00:00';\n" + SETUP + weekly
           + "UPDATE day_seal SET status='SEALED_EMPTY' WHERE business_day='2027-01-02' AND source='cash';"
           + weekly + "SET time_zone='+09:00';" + weekly)
    result = subprocess.run(
        [client, "--no-defaults", "--protocol=tcp", "--host=127.0.0.1", f"--port={port}",
         "-uroot", "--batch", "--raw", "--skip-column-names", "--database=lab_iso_week"],
        input=sql, text=True, capture_output=True, timeout=20,
    )
    if result.returncode:
        raise SystemExit(result.stderr)
    lines = result.stdout.splitlines()
    assert lines[0].startswith("8.0."), lines
    assert lines[1:] == [
        "2026-53\t2027-53\t202653\t202653",
        "4",
        "2026-12-28\t202653\t14\t13\tINCOMPLETE\tNULL\tNULL\tNULL",
        "2026-12-28\t202653\t14\t14\tREADY\t4\t1000\t3",
        "2026-12-28\t202653\t14\t14\tREADY\t4\t1000\t3",
    ], lines
    print("\n".join(lines))


if __name__ == "__main__":
    main(sys.argv[1:])
