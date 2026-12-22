import java.sql.Connection;
import java.sql.DriverManager;
import java.sql.ResultSet;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.Properties;

class WalletCodes {
    enum Old {
        SELF(4, "充值"), PARTNER(11, "充值");
        final int code; final String text;
        Old(int code, String text) { this.code = code; this.text = text; }
    }

    enum Current {
        PARTNER(11, "合作方入账"), SELF(4, "自行充值");
        final int code; final String text;
        Current(int code, String text) { this.code = code; this.text = text; }
    }

    record Entry(int code, String currency, long units, String remark) {}
    record Bucket(int code, String currency) {}

    static String label(Entry row) {
        for (Current e : Current.values()) if (e.code == row.code()) return e.text;
        return "未知类型 (" + row.code() + ")";
    }

    static boolean known(int code) {
        for (Current e : Current.values()) if (e.code == code) return true;
        return false;
    }

    static void require(boolean pass, String what) {
        if (!pass) throw new AssertionError(what);
    }

    static List<Entry> history(Connection c, long tenant, long account) throws Exception {
        try (var p = c.prepareStatement("""
                SELECT event_code,currency,amount_minor,booked_remark
                  FROM wallet_entry WHERE tenant_id=? AND account_id=? ORDER BY id
                """)) {
            p.setLong(1, tenant);
            p.setLong(2, account);
            var out = new ArrayList<Entry>();
            try (var rs = p.executeQuery()) {
                while (rs.next()) {
                    out.add(new Entry(rs.getInt(1), rs.getString(2),
                            rs.getLong(3), rs.getString(4)));
                }
            }
            return out;
        }
    }

    static Map<Bucket, Long> grouped(Connection c, long tenant, long account) throws Exception {
        try (var p = c.prepareStatement("""
                SELECT event_code,currency,SUM(amount_minor)
                  FROM wallet_entry WHERE tenant_id=? AND account_id=?
                 GROUP BY event_code,currency
                """)) {
            p.setLong(1, tenant);
            p.setLong(2, account);
            var out = new LinkedHashMap<Bucket, Long>();
            try (var rs = p.executeQuery()) {
                while (rs.next()) {
                    out.put(new Bucket(rs.getInt(1), rs.getString(2)),
                            rs.getBigDecimal(3).longValueExact());
                }
            }
            return out;
        }
    }

    record Report(List<Entry> rows, Map<Bucket, Long> totals) {}

    static Report report(String url, long tenant, long account) throws Exception {
        return report(url, tenant, account, () -> {});
    }

    // Test seam for a committed insert from a separate connection.
    interface BetweenReads { void run() throws Exception; }

    static Report report(String url, long tenant, long account, BetweenReads between) throws Exception {
        // Own a short-lived connection. Do not commit a caller's existing transaction.
        try (var c = connect(url, "wallet_reader", "LAB_DB_PASS")) {
            c.setTransactionIsolation(Connection.TRANSACTION_REPEATABLE_READ);
            c.setReadOnly(true);
            c.setAutoCommit(false);
            try {
                var rows = history(c, tenant, account); // first consistent read fixes the snapshot
                between.run();
                var totals = grouped(c, tenant, account);
                var result = new Report(List.copyOf(rows), Map.copyOf(totals));
                c.commit();
                return result;
            } catch (Exception failure) {
                try { c.rollback(); } catch (Exception rollback) { failure.addSuppressed(rollback); }
                throw failure;
            }
        }
    }

    static Connection connect(String url, String user, String passwordEnv) throws Exception {
        var props = new Properties();
        props.setProperty("user", user);
        props.setProperty("password", System.getenv(passwordEnv));
        props.setProperty("sslMode", "VERIFY_CA");
        props.setProperty("trustCertificateKeyStoreUrl", System.getenv("LAB_CA_STORE"));
        props.setProperty("trustCertificateKeyStoreType", "PKCS12");
        props.setProperty("trustCertificateKeyStorePassword", "changeit");
        props.setProperty("fallbackToSystemTrustStore", "false");
        props.setProperty("connectTimeout", "3000");
        props.setProperty("socketTimeout", "5000");
        return DriverManager.getConnection(url, props);
    }

    public static void main(String[] args) throws Exception {
        try (var c = connect(args[0], "wallet_reader", "LAB_DB_PASS")) {
            require(c.getMetaData().getDatabaseProductVersion().startsWith("8.0.46"), "unexpected MySQL");
            try (var st = c.createStatement(); ResultSet rs = st.executeQuery("SHOW STATUS LIKE 'Ssl_cipher'")) {
                require(rs.next() && !rs.getString(2).isEmpty(), "TLS is not active");
            }
            var rows = history(c, 7, 10);
            require(rows.size() == 4, "account/tenant scope");
            require(Old.SELF.ordinal() != Current.SELF.ordinal()
                    && Old.SELF.code == Current.SELF.code
                    && Old.PARTNER.code == Current.PARTNER.code, "independent of enum declaration order");
            require(Old.SELF.text.equals(Old.PARTNER.text), "old labels should collide");
            require(rows.get(0).equals(new Entry(4, "CNY", 500, "自助充值原备注")), "first booked remark");
            require(rows.get(1).equals(new Entry(11, "CNY", 100, "合作方代入账原备注")), "second booked remark");
            require(label(rows.get(0)).equals("自行充值") && label(rows.get(1)).equals("合作方入账"),
                    "current labels independent of stored remarks");
            require(rows.get(2).equals(new Entry(99, "CNY", 30, "新来源原备注"))
                    && label(rows.get(2)).equals("未知类型 (99)") && !known(99), "unknown preserved on read");
            var result = grouped(c, 7, 10);
            require(result.equals(Map.of(new Bucket(4, "CNY"), 500L, new Bucket(11, "CNY"), 100L,
                    new Bucket(99, "CNY"), 30L, new Bucket(4, "USD"), 20L)), "currency/code sums");
            var legacy = Map.of(Old.SELF.code, Old.SELF.text, Old.PARTNER.code, Old.PARTNER.text);
            long wrong = rows.stream().filter(r -> r.currency().equals("CNY")
                    && "充值".equals(legacy.get(r.code()))).mapToLong(Entry::units).sum();
            require(wrong == 600, "group by old presentation merges two meanings");
            // Reporting policy, not a consequence of text: only self recharge counts here.
            long approvedReport = result.get(new Bucket(Current.SELF.code, "CNY"));
            require(approvedReport == 500, "explicit report mapping");
            require(history(c, 7, 10).equals(rows), "rendering never rewrites booked facts");
            System.out.println("CNY code 4=500, 11=100, unknown 99=30; USD code 4=20 separately");
            System.out.println("old label merges 600; explicit self-recharge subtotal=500; historical remarks unchanged");
        }
    }
}
