import java.sql.*;

public class Verify {
    record Request(int member, String key, int sku, int units, int version, int cents) {}
    record Reply(String code, String id, int cents) {}

    static void must(boolean value, String label) {
        if (!value) throw new AssertionError(label);
        System.out.println(label);
    }

    static PreparedStatement bind(Connection c, String sql, Object... args) throws SQLException {
        var p = c.prepareStatement(sql);
        try {
            for (int i=0; i<args.length; i++) p.setObject(i+1, args[i]);
            return p;
        } catch (SQLException ex) {
            p.close();
            throw ex;
        }
    }

    static int write(Connection c, String sql, Object... args) throws SQLException {
        try (var p = bind(c, sql, args)) { return p.executeUpdate(); }
    }

    static int integer(Connection c, String sql) throws SQLException {
        try (var p = c.createStatement(); var rs = p.executeQuery(sql)) {
            if (!rs.next()) throw new SQLException("expected one row");
            return rs.getInt(1);
        }
    }

    static Reply submit(Connection c, Request r) throws SQLException {
        if (r.units() <= 0 || r.cents() < 0) throw new IllegalArgumentException("invalid input");
        c.setAutoCommit(false);
        try {
            Reply reply = decide(c, r);
            if (reply.code().equals("NEW") || reply.code().equals("REPLAY")) c.commit();
            else c.rollback();
            return reply;
        } catch (SQLException | RuntimeException ex) {
            // Fixture owns this connection; real ambiguous COMMIT requires a new connection.
            try { c.rollback(); } catch (SQLException rollback) { ex.addSuppressed(rollback); }
            throw ex;
        }
    }

    static Reply decide(Connection c, Request r) throws SQLException {
        // Serializes all submissions for the authenticated member, even with a different SKU.
        try (var p = bind(c, "SELECT id FROM member_guard WHERE id=? FOR UPDATE", r.member());
             var rs = p.executeQuery()) {
            if (!rs.next()) return new Reply("UNKNOWN_MEMBER", null, 0);
        }
        try (var p = bind(c, """
            SELECT order_id,sku,units,quote_version,unit_cents,total_cents
            FROM receipt WHERE member_id=? AND request_key=? FOR UPDATE
            """, r.member(), r.key()); var rs = p.executeQuery()) {
            if (rs.next()) {
                boolean same = rs.getInt(2)==r.sku() && rs.getInt(3)==r.units()
                    && rs.getInt(4)==r.version() && rs.getInt(5)==r.cents();
                return same ? new Reply("REPLAY", rs.getString(1), rs.getInt(6))
                            : new Reply("CONFLICT", null, 0);
            }
        }
        int units;
        // In this single-SKU fixture version, price and stock share the same locked row.
        try (var p = bind(c, "SELECT price_version,cents,stock FROM sku WHERE id=? FOR UPDATE",
                r.sku()); var rs = p.executeQuery()) {
            if (!rs.next() || rs.getInt(1)!=r.version() || rs.getInt(2)!=r.cents())
                return new Reply("REQUOTE", null, 0);
            units = rs.getInt(3);
        }
        if (units < r.units()) return new Reply("NO_STOCK", null, 0);
        String id = java.util.UUID.randomUUID().toString();
        int total = Math.multiplyExact(r.cents(), r.units());
        if (write(c, "UPDATE sku SET stock=stock-? WHERE id=?", r.units(), r.sku()) != 1)
            throw new SQLException("stock write failed");
        write(c, "INSERT INTO receipt VALUES (?,?,?,?,?,?,?,?)", r.member(), r.key(),
                id, r.sku(), r.units(), r.version(), r.cents(), total);
        return new Reply("NEW", id, total);
    }

    public static void main(String[] args) throws Exception {
        // Connector/J defaults to reading credentials separately from the URL.
        try (var c = DriverManager.getConnection(args[0], "root", System.getenv("LAB_MYSQL_PASSWORD"));
             var price = DriverManager.getConnection(args[0], "root", System.getenv("LAB_MYSQL_PASSWORD"))) {
            write(price, "UPDATE sku SET price_version=2,cents=1500 WHERE id=7");
            must(submit(c, new Request(11,"same-key",7,1,1,1200)).code().equals("REQUOTE")
                && integer(price,"SELECT stock FROM sku")==3
                && integer(price,"SELECT COUNT(*) FROM receipt")==0,
                "old v1/1200 rejected: stock 3, no receipt");
            var fresh = new Request(11,"same-key",7,1,2,1500);
            var accepted = submit(c, fresh);
            must(accepted.code().equals("NEW") && accepted.cents()==1500
                && integer(price,"SELECT stock FROM sku")==2, "v2/1500 accepted and reserved once");
            // Discard the response as if it were lost; the price changes before retry.
            write(price, "UPDATE sku SET price_version=3,cents=1700 WHERE id=7");
            Reply replay;
            try (var retry = DriverManager.getConnection(args[0], "root",
                    System.getenv("LAB_MYSQL_PASSWORD"))) {
                replay = submit(retry, fresh);
            }
            must(replay.equals(new Reply("REPLAY", accepted.id(), 1500))
                && integer(price,"SELECT stock FROM sku")==2
                && integer(price,"SELECT COUNT(*) FROM receipt")==1,
                "same accepted key after v3 returns original id/1500; no second reservation");
            must(submit(c, new Request(11,"same-key",7,2,2,1500)).code().equals("CONFLICT")
                && submit(c, new Request(11,"same-key",7,1,3,1700)).code().equals("CONFLICT")
                && integer(price,"SELECT stock FROM sku")==2,
                "changed quantity or quote on accepted key rejected");
            var other = submit(c, new Request(12,"same-key",7,1,3,1700));
            must(other.code().equals("NEW") && other.cents()==1700 && !other.id().equals(accepted.id())
                && integer(price,"SELECT stock FROM sku")==1
                && integer(price,"SELECT COUNT(*) FROM receipt")==2,
                "other member's same key uses own order; stock 1, two receipts");
        }
    }
}
