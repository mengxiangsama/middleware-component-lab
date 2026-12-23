"""Real MySQL smoke test using temporary tables in a dedicated isolated schema."""
from pathlib import Path
import subprocess
import sys

LAB = Path(__file__).resolve().parent
SETUP = """
CREATE TEMPORARY TABLE format_contract(
    source VARCHAR(30) NOT NULL, format_rev INT NOT NULL,
    unit VARCHAR(2) NOT NULL CHECK(unit IN ('s','ms')),
    PRIMARY KEY(source, format_rev)
);
CREATE TEMPORARY TABLE raw_visit(
    event_id INT PRIMARY KEY, source VARCHAR(30) NOT NULL, format_rev INT NOT NULL,
    raw_epoch BIGINT NULL
);
CREATE TEMPORARY TABLE normalized(
    event_id INT PRIMARY KEY, epoch_ms BIGINT NULL, input_status VARCHAR(20) NOT NULL,
    KEY time_range(epoch_ms)
);
INSERT INTO format_contract VALUES ('homepage',1,'s'), ('homepage',2,'ms');
INSERT INTO raw_visit VALUES
    (1,'homepage',1,1797955199),
    (2,'homepage',2,1797955199999),
    (3,'homepage',1,1797955200),
    (4,'homepage',2,1797955200001),
    (5,'homepage',2,1798041599999),
    (6,'homepage',1,1798041600),
    (7,'homepage',2,1798041600000),
    (8,'homepage',1,1797955200010),
    (9,'homepage',3,1797955200020),
    (10,'homepage',2,1797955200),
    (11,'homepage',1,9223372036854775807),
    (12,'homepage',1,NULL);
"""
# Dec 23, 2026 in Beijing: [Dec 22 16:00 UTC, Dec 23 16:00 UTC).
DAY = """
SELECT 'provisional', GROUP_CONCAT(event_id ORDER BY event_id), COUNT(*)
FROM normalized
WHERE epoch_ms >= 1797955200000 AND epoch_ms < 1798041600000;
SELECT 'publish', IF(COUNT(*) = 0,'ready','blocked'), COUNT(*)
FROM normalized WHERE input_status <> 'ok';
"""
CORRECTED = """
-- Synthetic replacement batch, after checking each raw event against its producer.
UPDATE raw_visit SET format_rev=2 WHERE event_id IN (8,9);
UPDATE raw_visit SET raw_epoch=1797955200030 WHERE event_id=10;
UPDATE raw_visit SET raw_epoch=1797955201 WHERE event_id=11;
UPDATE raw_visit SET raw_epoch=1797955202 WHERE event_id=12;
"""


def main(args):
    if len(args) != 2 or not args[1].isdigit() or not 1024 <= int(args[1]) <= 65535:
        raise SystemExit("usage: verify.py MYSQL_CLIENT DISPOSABLE_LOOPBACK_PORT")
    if not __debug__:
        raise SystemExit("enable Python assertions")
    client, port = args
    normalize = (LAB / "normalize.sql").read_text()
    sql = (
        "SELECT VERSION(); SET time_zone='+00:00';\n"
        + SETUP + normalize + DAY
        + "SELECT event_id,input_status FROM normalized WHERE input_status<>'ok' ORDER BY event_id;\n"
        + "SET time_zone='+09:00';\n" + normalize + DAY + CORRECTED + normalize + DAY
    )
    out = subprocess.run(
        [client, "--no-defaults", "--protocol=tcp", "--host=127.0.0.1", f"--port={port}", "-uroot",
         "--batch", "--raw", "--skip-column-names", "--database=lab_epoch_units"],
        input=sql, text=True, check=True, capture_output=True, timeout=20,
    ).stdout.splitlines()
    assert out[0].startswith("8.0."), out
    assert out[1:] == [
        "provisional\t3,4,5\t3", "publish\tblocked\t5",
        "8\toutside-window", "9\tunknown-format", "10\toutside-window",
        "11\toutside-window", "12\tmissing-time",
        "provisional\t3,4,5\t3", "publish\tblocked\t5",
        "provisional\t3,4,5,8,9,10,11,12\t8", "publish\tready\t0",
    ], out
    print("\n".join(out))


if __name__ == "__main__":
    main(sys.argv[1:])
