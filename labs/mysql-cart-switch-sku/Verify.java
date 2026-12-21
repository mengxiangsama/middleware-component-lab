import java.sql.*;
import java.util.Arrays;
import java.util.Properties;

public class Verify {
    record Request(long tenant, long buyer, long gen, String key, long from, long rev, long to) {}
    record Result(String status, long line, long qty) {}

    static void params(PreparedStatement s, Object... args) throws SQLException {
        for (int i = 0; i < args.length; i++) s.setObject(i + 1, args[i]);
    }

    static long[] one(Connection c, String sql, Object... args) throws SQLException {
        try (var s = c.prepareStatement(sql)) {
            params(s, args);
            try (var r = s.executeQuery()) {
                if (!r.next()) return null;
                long[] row = new long[r.getMetaData().getColumnCount()];
                for (int i = 0; i < row.length; i++) row[i] = r.getLong(i + 1);
                if (r.next()) throw new SQLException("expected one row");
                return row;
            }
        }
    }

    static int update(Connection c, String sql, Object... args) throws SQLException {
        try (var s = c.prepareStatement(sql)) {
            params(s, args);
            return s.executeUpdate();
        }
    }

    static void changed(Connection c, String sql, Object... args) throws SQLException {
        if (update(c, sql, args) != 1) throw new SQLException("expected one affected row");
    }

    static long[] sku(Connection c, long tenant, long id) throws SQLException {
        return one(c, "SELECT product,listed,stock FROM product_sku WHERE tenant=? AND sku=? FOR UPDATE",
                   tenant, id);
    }

    static long[] bySku(Connection c, Request r) throws SQLException {
        return one(c, "SELECT id,qty FROM cart_line WHERE tenant=? AND buyer=? AND generation=? AND sku=? FOR UPDATE",
                   r.tenant, r.buyer, r.gen, r.to);
    }

    static Result reject(String why) { return new Result(why, 0, 0); }

    static Result work(Connection c, Request r) throws SQLException {
        long[] owner = one(c, "SELECT generation FROM cart_owner WHERE tenant=? AND buyer=? FOR UPDATE",
                           r.tenant, r.buyer);
        if (owner == null) return reject("NO_CART");
        // Same request ID only within the authenticated tenant and buyer.
        long[] previous = one(c, """
                SELECT generation,from_line,from_rev,to_sku,result_line,qty FROM switch_receipt
                WHERE tenant=? AND buyer=? AND request_id=? FOR UPDATE
                """, r.tenant, r.buyer, r.key);
        if (previous != null)
            return previous[0] == r.gen && previous[1] == r.from && previous[2] == r.rev && previous[3] == r.to
                ? new Result("REPLAY", previous[4], previous[5]) : reject("CONFLICT");
        if (owner[0] != r.gen) return reject("STALE_CART");
        long[] from = one(c, """
                SELECT sku,qty,rev FROM cart_line WHERE tenant=? AND buyer=? AND generation=? AND id=? FOR UPDATE
                """, r.tenant, r.buyer, r.gen, r.from);
        if (from == null || from[2] != r.rev) return reject("STALE_LINE");
        if (from[0] == r.to) return reject("SAME_SKU");
        long[] lo = sku(c, r.tenant, Math.min(from[0], r.to));
        long[] hi = sku(c, r.tenant, Math.max(from[0], r.to));
        long[] source = from[0] < r.to ? lo : hi;
        long[] target = from[0] < r.to ? hi : lo;
        if (source == null || source[1] != 1) return reject("SOURCE_DELISTED");
        // Source stock 0 is allowed. Target must be a sellable option for the same product.
        if (target == null || target[1] != 1 || target[0] != source[0])
            return reject("TARGET_INELIGIBLE");
        long[] destination = bySku(c, r);
        long qty = from[1] + (destination == null ? 0 : destination[1]);
        if (qty > target[2]) return reject("INSUFFICIENT");
        long resultId;
        if (destination == null) {
            changed(c, "INSERT INTO cart_line (tenant,buyer,generation,sku,qty) VALUES (?,?,?,?,?)",
                    r.tenant, r.buyer, r.gen, r.to, qty);
            resultId = bySku(c, r)[0];
        } else {
            resultId = destination[0];
            changed(c, "UPDATE cart_line SET qty=?,rev=rev+1 WHERE id=?", qty, resultId);
        }
        changed(c, "DELETE FROM cart_line WHERE id=?", r.from);
        changed(c, "INSERT INTO switch_receipt VALUES (?,?,?,?,?,?,?,?,?)",
                r.tenant, r.buyer, r.key, r.gen, r.from, r.rev, r.to, resultId, qty);
        return new Result("SWITCHED", resultId, qty);
    }

    static Result change(Connection c, Request r) throws SQLException {
        if (!c.getAutoCommit() || !r.key.matches("[A-Za-z0-9_-]{1,64}") ||
            Math.min(Math.min(r.tenant,r.buyer), Math.min(Math.min(r.gen,r.from), Math.min(r.rev,r.to))) < 1)
            throw new IllegalArgumentException("expected a new scoped request on an idle connection");
        c.setAutoCommit(false);
        try {
            Result result = work(c, r);
            c.commit();
            return result;
        } catch (SQLException | RuntimeException e) {
            try { c.rollback(); }
            catch (SQLException failure) {
                e.addSuppressed(failure);
                // Don't put a transaction with unknown state back into service.
                try { c.close(); } catch (SQLException close) { e.addSuppressed(close); }
            }
            throw e;
        } finally {
            if (!c.isClosed()) c.setAutoCommit(true);
        }
    }

    static void req(boolean ok, String why) {
        if (!ok) throw new AssertionError(why);
    }

    static void eq(Result actual, Result expected) {
        req(actual.equals(expected), actual + " != " + expected);
    }

    static void row(Connection c, long buyer, long sku, long... expected) throws SQLException {
        long[] actual = one(c, "SELECT id,qty,rev FROM cart_line WHERE tenant=7 AND buyer=? AND generation=1 AND sku=?",
                            buyer, sku);
        req(Arrays.equals(actual, expected.length == 0 ? null : expected), Arrays.toString(actual));
    }

    public static void main(String[] args) throws Exception {
        Properties cfg = new Properties();
        cfg.setProperty("user", "root");
        cfg.setProperty("password", System.getenv("LAB_MYSQL_PASSWORD"));
        try (var api = DriverManager.getConnection(args[0], cfg);
             var obs = DriverManager.getConnection(args[0], cfg)) {
            var r = new Request(7,10,1,"switch",1,1,102);
            eq(change(api, r), reject("INSUFFICIENT"));
            row(obs,10,101,1,2,1); row(obs,10,102,2,3,1);
            changed(obs, "UPDATE product_sku SET listed=0 WHERE tenant=7 AND sku=101");
            eq(change(api, r), reject("SOURCE_DELISTED"));
            row(obs,10,101,1,2,1); row(obs,10,102,2,3,1);
            changed(obs, "UPDATE product_sku SET listed=1 WHERE tenant=7 AND sku=101");
            changed(obs, "UPDATE product_sku SET stock=6 WHERE tenant=7 AND sku=102");

            update(obs, """
                CREATE TRIGGER reject_receipt BEFORE INSERT ON switch_receipt FOR EACH ROW
                SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT='test failure'
                """);
            try {
                change(api, r);
                throw new AssertionError("receipt insert should fail");
            } catch (SQLException expected) {
                req("45000".equals(expected.getSQLState()), expected.toString());
            } finally { update(obs, "DROP TRIGGER reject_receipt"); }
            row(obs,10,101,1,2,1); row(obs,10,102,2,3,1);
            req(one(obs, "SELECT COUNT(*) FROM switch_receipt")[0] == 0, "failure left a receipt");
            eq(change(api, r), new Result("SWITCHED",2,5));
            row(obs,10,101); row(obs,10,102,2,5,2);
            eq(change(api, r), new Result("REPLAY",2,5));
            eq(change(api,new Request(7,10,1,"switch",1,1,101)), reject("CONFLICT"));

            // A new A row has the same SKU, quantity and revision, but not the old line ID.
            changed(obs, "DELETE FROM cart_line WHERE buyer=20 AND sku=101");
            changed(obs, "INSERT INTO cart_line(tenant,buyer,generation,sku,qty) VALUES(7,20,1,101,2)");
            long replacement = one(obs, "SELECT id FROM cart_line WHERE buyer=20 AND sku=101")[0];
            req(replacement != 3, "line identity reused");
            eq(change(api,new Request(7,20,1,"old",3,1,102)), reject("STALE_LINE"));
            row(obs,20,101,replacement,2,1); row(obs,20,102,4,3,1);
            changed(obs, "DELETE FROM cart_line WHERE buyer=20 AND sku=102");
            Result newLine = change(api,new Request(7,20,1,"fresh",replacement,1,102));
            eq(newLine, new Result("SWITCHED",newLine.line,2));
            row(obs,20,101); row(obs,20,102,newLine.line,2,1);
            req(one(obs,"SELECT stock FROM product_sku WHERE tenant=7 AND sku=101")[0] == 0, "source stock moved");
            req(one(obs,"SELECT stock FROM product_sku WHERE tenant=7 AND sku=102")[0] == 6, "target stock moved");
            req(one(obs,"SELECT COUNT(*) FROM switch_receipt")[0] == 2, "wrong receipt count");
            System.out.println("A(out of stock) 2 + B 3 => B 5 once; insufficient/delisted/receipt rollback preserved both");
            System.out.println("Recreated A rejected old switch by row ID; original replay = 5; B stock unchanged at 6");
            System.out.println("Java " + Runtime.version() + ", " + api.getMetaData().getDriverVersion());
        }
    }
}
