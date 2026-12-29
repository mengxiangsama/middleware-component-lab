import java.nio.file.Files;
import java.nio.file.Path;
import java.sql.Connection;
import java.sql.SQLException;

/** No channel requests. Only the local reservation can be retried here. */
final class VerifyBusy extends Verify {
    static void absent(Connection reader) throws SQLException {
        equal(attempt(reader, "busy-b", "B"), null);
        equal(line(reader, "busy-b", false), new Line(1, 999, 0, 0, null));
    }

    public static void main(String[] args) throws Exception {
        url = "jdbc:h2:file:" + Path.of(args[1]).toAbsolutePath() + ";WRITE_DELAY=0;LOCK_TIMEOUT=250";
        try (var holder = connect(); var init = holder.createStatement(); var reader = connect()) {
            for (String sql : Files.readString(Path.of(args[0])).split(";"))
                if (!sql.isBlank()) init.execute(sql);
            SharedPayment.payment(holder, "busy", 1);
            holder.setAutoCommit(false);
            lockPayment(holder, "busy-a");
            try (var first = connect()) {
                try {
                    reserve(first, "busy-b", "B", 1);
                    throw new AssertionError("payment lock bypassed");
                } catch (SQLException ex) {
                    equal(ex.getErrorCode(), 50200);
                    equal(ex.getSuppressed().length, 0);
                    equal(first.getAutoCommit(), true);
                }
                // A different connection can take the line lock even before first closes.
                reader.setAutoCommit(false);
                line(reader, "busy-b", true);
                reader.rollback();
                reader.setAutoCommit(true);
                absent(reader);
                SharedPayment.audit(reader, "busy", 1, 0, 0);
            } finally {
                holder.rollback();
            }
            System.out.println("50200: B absent, line unlocked, held=0");
        }
        url += ";IFEXISTS=TRUE";
        try (var writer = connect(); var reader = connect()) {
            absent(reader);
            equal(reserve(writer, "busy-a", "A", 3), new Attempt(3, 1, "PENDING"));
            ZeroCash.reject(SharedPayment.FULL, () -> reserve(writer, "busy-b", "B", 1));
            absent(reader);
            SharedPayment.audit(reader, "busy", 1, 1, 0);
            System.out.println("reopen: prior=1 A=1 available=998 B=999 rejected");
            equal(settle(writer, "busy-a", "A", Result.FAILED), true);
            equal(reserve(writer, "busy-b", "B", 1), SharedPayment.LARGE);
            equal(reserve(writer, "busy-b", "B", 1), SharedPayment.LARGE);
            equal(line(reader, "busy-b", false).pending(), "B");
            SharedPayment.audit(reader, "busy", 1, 999, 0);
            System.out.println("A failed: B replayed, held=999 once, available=0");
        }
    }
}
