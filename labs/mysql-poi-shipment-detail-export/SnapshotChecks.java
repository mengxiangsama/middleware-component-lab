import java.nio.file.*;
import java.sql.*;
import java.util.Set;
import java.util.stream.Collectors;

import static java.sql.Connection.*;

final class SnapshotChecks {
    private static final int SECOND = 1_048_576;
    private static final int TOTAL = SECOND + 1;
    private static final int REPLACEMENT = TOTAL + 1;
    private static final int ACCOUNT = 42;

    static void seed() throws Exception {
        try (var db = Export.connect(); var s = db.createStatement()) {
            s.execute("""
                    CREATE TABLE dispatch (
                        account_id BIGINT NOT NULL, id BIGINT NOT NULL,
                        waybill CHAR(20) NOT NULL, warehouse VARCHAR(12) NOT NULL,
                        parcels INT NOT NULL, PRIMARY KEY(account_id, id)
                    ) ENGINE=InnoDB
                    """);
            s.execute("""
                    CREATE TEMPORARY TABLE seq AS
                    WITH RECURSIVE digits(n) AS (
                        SELECT 0 UNION ALL SELECT n+1 FROM digits WHERE n<511
                    ) SELECT n FROM digits
                    """);
            s.execute("CREATE TEMPORARY TABLE seq2 AS SELECT n FROM seq");
            for (int offset = 0; offset < SECOND; offset += 512 * 512) {
                int count = s.executeUpdate("""
                        INSERT INTO dispatch
                        SELECT 42, n, CONCAT('000123456789', 10000000+n), 'east', 1+MOD(n,4)
                        FROM (SELECT a.n*512+b.n+1+%d AS n FROM seq a CROSS JOIN seq2 b) ids
                        ORDER BY n
                        """.formatted(offset));
                Export.check(count == 512 * 512, "seed chunk");
            }
            s.executeUpdate("""
                    INSERT INTO dispatch VALUES
                    (42,1048577,'00012345678911048577','east',2),
                    (43,1048576,'00012345678911048576','other',999)
                    """);
        }
    }

    // One commit changes an already consumed row and swaps a not-yet-read waybill.
    static void change(boolean undo) throws SQLException {
        try (var db = Export.connect(); var s = db.createStatement()) {
            db.setAutoCommit(false);
            try {
                String depot = undo ? "east" : "west";
                int remove = undo ? REPLACEMENT : SECOND;
                int insert = undo ? SECOND : REPLACEMENT;
                Export.check(s.executeUpdate("UPDATE dispatch SET warehouse='" + depot +
                        "' WHERE account_id=42 AND id=1") == 1, "change first");
                Export.check(s.executeUpdate("DELETE FROM dispatch WHERE account_id=42 AND id=" + remove) == 1,
                        "remove one");
                Export.check(s.executeUpdate("INSERT INTO dispatch VALUES (42," + insert +
                        ",'000123456789" + (10_000_000 + insert) + "','east',1)") == 1, "replace one");
                db.commit();
            } catch (SQLException | AssertionError failure) {
                db.rollback();
                throw failure;
            }
        }
    }

    // No database cursor, workbook or SQL in the independent expected sequence.
    static SnapshotExport.Manifest expected(boolean newFirst, boolean newTail) throws Exception {
        var audit = new SnapshotExport.Audit();
        for (int i = 1; i <= TOTAL; i++) {
            int id = newTail && i >= SECOND ? i + 1 : i;
            audit.add("000123456789" + (10_000_000 + id), newFirst && i == 1 ? "west" : "east",
                    id == REPLACEMENT ? 1 : 1 + id % 4);
        }
        return audit.finish();
    }

    static void afterFirst(long last) throws SQLException {
        if (last == SnapshotExport.BATCH) change(false);
    }

    static void files(Path out, String... names) throws Exception {
        try (var list = Files.list(out)) {
            Export.check(list.map(p -> p.getFileName().toString()).collect(Collectors.toSet()).equals(Set.of(names)),
                    "unexpected final or staging artifacts");
        }
    }

    public static void main(String[] args) throws Exception {
        Path out = Files.createDirectory(Path.of(args[0]).resolve("verified"));
        var first = out.resolve("first.xlsx");
        var retry = out.resolve("retry.xlsx");
        seed();
        var before = expected(false, false);
        var mixed = expected(false, true);
        var after = expected(true, true);
        Export.check(before.rows() == TOTAL && before.parcels() == 2_621_442
                && before.parcels() == mixed.parcels() && before.parcels() == after.parcels()
                && Set.of(before.sha256(), mixed.sha256(), after.sha256()).size() == 3, "control manifests");
        System.out.println("PASS source: 1048577 waybills, 2621442 parcels, separate account 43");

        try {
            SnapshotExport.export(ACCOUNT, first, TRANSACTION_READ_COMMITTED, SnapshotChecks::afterFirst);
            throw new AssertionError("mixed workbook published");
        } catch (SnapshotExport.Mismatch e) {
            Export.check(e.expected.equals(before) && e.actual.equals(mixed), "mixed digest");
        }
        files(out);
        System.out.println("PASS READ COMMITTED: same counts, old first + new tail rejected; no file, sha256="
                + mixed.sha256());

        change(true);
        var one = SnapshotExport.export(ACCOUNT, first, TRANSACTION_REPEATABLE_READ, SnapshotChecks::afterFirst);
        Export.check(one.equals(before), "snapshot digest");
        files(out, "first.xlsx");
        System.out.println("PASS REPEATABLE READ: 1048575 + 2 rows, east, tail 1048576/1048577, sha256=" + one.sha256());

        try {
            SnapshotExport.export(ACCOUNT, retry, TRANSACTION_REPEATABLE_READ, last -> {
                // The corrected source has no ID 1048576: row 1048576 now holds ID 1048577.
                if (last == TOTAL) throw new SQLException("injected after sheet two began");
            });
            throw new AssertionError("partial file");
        } catch (IllegalStateException e) {
            Export.check(e.getCause() instanceof SQLException
                    && "injected after sheet two began".equals(e.getCause().getMessage()), "wrong failure");
        }
        files(out, "first.xlsx");
        System.out.println("PASS batch failure after 1048576: no new file or stage");

        var two = SnapshotExport.export(ACCOUNT, retry);
        Export.check(two.equals(after), "retry digest");
        Export.check(SnapshotExport.readBack(first).equals(before), "first result changed");
        files(out, "first.xlsx", "retry.xlsx");
        System.out.println("PASS new snapshot: west, tail 1048577/1048578, first intact, sha256=" + two.sha256());
    }
}
