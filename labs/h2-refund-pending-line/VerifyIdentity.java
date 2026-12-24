import java.nio.file.Files;
import java.nio.file.Path;
import java.sql.Connection;
import java.sql.SQLException;
import java.util.List;

/** Offline migration rehearsal on disposable copies of a closed H2 database. */
final class VerifyIdentity extends Verify {
    // Deliberately out of order, independent of the query result.
    static final List<BatchRefund.ApprovedChild> APPROVAL = List.of(
            new BatchRefund.ApprovedChild("C", "r3", 1, 200),
            new BatchRefund.ApprovedChild("A", "r1", 1, 600),
            new BatchRefund.ApprovedChild("B", "r2", 1, 200));

    static List<String> pending(List<BatchRefund.Child> rows) {
        return rows.stream().filter(row -> row.status().equals("PENDING"))
                .map(BatchRefund.Child::ref).toList();
    }

    static void reject(Connection c, List<BatchRefund.ApprovedChild> parts, String message)
            throws SQLException {
        try {
            BatchRefund.inspectApproved(c, "pay", "S", parts);
            throw new AssertionError("released mismatched batch");
        } catch (IllegalStateException | IllegalArgumentException error) {
            equal(error.getMessage(), message);
        }
    }

    static String file(Path root, String name) {
        return "jdbc:h2:file:" + root.resolve(name).toAbsolutePath() + ";WRITE_DELAY=0";
    }

    public static void main(String[] args) throws Exception {
        Path root = Path.of(args[1]);
        url = file(root, "source");
        try (var db = connect(); var ddl = db.createStatement()) {
            equal(db.getMetaData().getDatabaseProductVersion().startsWith("2.3.232 "), true);
            for (String sql : Files.readString(Path.of(args[0])).split(";"))
                if (!sql.isBlank()) ddl.execute(sql);
            SplitRecovery.setup(db);
        }
        for (String name : List.of("missing", "swapped", "clean")) {
            Files.copy(root.resolve("source.mv.db"), root.resolve(name + ".mv.db"));
            url = file(root, name) + ";IFEXISTS=TRUE";
            try (var db = connect()) {
                if (name.equals("missing")) {
                    update(db, "DELETE FROM refund_attempt WHERE line_id='B' AND id='S'");
                } else if (name.equals("swapped")) {
                    update(db, "UPDATE refund_attempt SET part_ref='hold' WHERE part_ref='r2'");
                    update(db, "UPDATE refund_attempt SET part_ref='r2' WHERE part_ref='r3'");
                    update(db, "UPDATE refund_attempt SET part_ref='r3' WHERE part_ref='hold'");
                }
            }
            try (var db = connect()) {
                var raw = BatchRefund.inspectSplit(db, "pay", "S");
                if (name.equals("missing")) {
                    equal(raw.size(), 2);
                    equal(pending(raw), List.of());
                    reject(db, APPROVAL, "missing split detail");
                } else if (name.equals("swapped")) {
                    equal(raw.stream().mapToInt(BatchRefund.Child::cents).sum(), 1000);
                    equal(pending(raw), List.of("r3"));
                    reject(db, APPROVAL, "unexpected split detail");
                } else {
                    reject(db, APPROVAL.subList(0, 2), "unexpected split detail");
                    var a = APPROVAL.get(1);
                    var b = APPROVAL.get(2);
                    reject(db, List.of(a, a), "invalid split approval");
                    reject(db, List.of(a, new BatchRefund.ApprovedChild("B", "r1", 1, 200)),
                            "invalid split approval");
                    for (var changed : List.of(new BatchRefund.ApprovedChild("C", "r3", 2, 200),
                            new BatchRefund.ApprovedChild("C", "r3", 1, 201)))
                        reject(db, List.of(a, b, changed), "unexpected split detail");
                    equal(pending(BatchRefund.inspectApproved(db, "pay", "S", APPROVAL)), List.of("r2"));
                    SplitRecovery.audit(db, false);
                    equal(VerifySplit.post(db, "B", Result.SUCCESS), true);
                    equal(VerifySplit.post(db, "B", Result.SUCCESS), false);
                    continue;
                }
                equal(BatchRefund.inspectSplit(db, "pay", "S"), raw);
                System.out.println("PASS " + name + " raw pending=" + pending(raw) + " blocked");
            }
        }
        try (var db = connect()) {
            SplitRecovery.audit(db, true);
            equal(pending(BatchRefund.inspectApproved(db, "pay", "S", APPROVAL)), List.of());
            System.out.println("PASS clean query=[r2] paid=800 C2-held=200 replay=0");
        }
    }
}
