"""Optional, append-only DuckDB evidence for one report source and one local writer."""
from paired import Decision, Report, read_day


RULE = "30-full-days/after-first-ms/v1"


def initialize(db):
    db.execute("""
        CREATE TABLE IF NOT EXISTS paid_release (
            release_id VARCHAR PRIMARY KEY,
            report_day DATE NOT NULL,
            rule_id VARCHAR NOT NULL,
            visitors BIGINT NOT NULL,
            first_paid BIGINT NOT NULL,
            returned_paid BIGINT NOT NULL
        )
    """)
    db.execute("""
        CREATE TABLE IF NOT EXISTS paid_member (
            release_id VARCHAR NOT NULL REFERENCES paid_release(release_id),
            member_id BIGINT NOT NULL,
            previous_day DATE,
            first_state VARCHAR NOT NULL,
            return_state VARCHAR NOT NULL,
            CHECK (first_state <> 'DELAYED_FIRST_VISIT_PAID' OR return_state <> 'RETURNED_PAID'),
            PRIMARY KEY (release_id, member_id)
        )
    """)


def read_release(db, release_id):
    """An empty report has a header. A missing release returns None."""
    header = db.execute("""
        SELECT report_day, rule_id, visitors, first_paid, returned_paid
        FROM paid_release WHERE release_id = ?
    """, [release_id]).fetchone()
    if header is None:
        return None
    day, rule, *counts = header
    if rule != RULE:
        raise ValueError("different report rules")
    rows = db.execute("""
        SELECT member_id, previous_day, first_state, return_state
        FROM paid_member WHERE release_id = ? ORDER BY member_id
    """, [release_id]).fetchall()
    report = Report(day, tuple(Decision(*row) for row in rows))
    if counts != [len(rows), len(report.first_paid), len(report.returned_paid)]:
        raise ValueError("archive totals disagree with detail")
    return report


def publish(db, release_id, day, open_source):
    """Use an idle connection. An already committed release never re-queries the source."""
    if not isinstance(release_id, str) or not release_id.strip():
        raise ValueError("missing release id")
    saved = read_release(db, release_id)
    if saved is not None:
        if saved.day != day:
            raise ValueError("release id already used for a different day")
        return saved

    report = read_day(open_source, day)
    db.execute("BEGIN TRANSACTION")
    try:
        db.execute("INSERT INTO paid_release VALUES (?, ?, ?, ?, ?, ?)", [
            release_id, day, RULE, len(report.decisions), len(report.first_paid), len(report.returned_paid)
        ])
        if report.decisions:
            db.executemany("INSERT INTO paid_member VALUES (?, ?, ?, ?, ?)",
                           [(release_id, *row) for row in report.decisions])
        if read_release(db, release_id) != report:
            raise ValueError("archive verification failed")
    except BaseException:
        db.execute("ROLLBACK")
        raise
    # If commit acknowledgement is lost, reopen the file and query the same release id.
    db.execute("COMMIT")
    return report
