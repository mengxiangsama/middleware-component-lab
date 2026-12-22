import java.math.BigInteger;
import java.sql.Connection;
import java.util.List;
import java.util.Map;

class VerifySnapshot extends WalletCodes {
    static final long TENANT = (1L << 32) + 7;
    static final long ACCOUNT = (1L << 32) + 10;
    static final Bucket SELF = new Bucket(4, "CNY");

    static void post(Connection writer, long id, long amount) throws Exception {
        try (var p = writer.prepareStatement("INSERT INTO wallet_entry VALUES(?,?,?,4,'CNY',?,'new')")) {
            p.setLong(1, id);
            p.setLong(2, TENANT);
            p.setLong(3, ACCOUNT);
            p.setLong(4, amount);
            require(writer.getAutoCommit() && p.executeUpdate() == 1, "commit new entry");
        }
    }

    static long detail(List<Entry> rows) {
        var result = BigInteger.ZERO;
        for (var row : rows) {
            if (row.code() == 4 && row.currency().equals("CNY"))
                result = result.add(BigInteger.valueOf(row.units()));
        }
        return result.longValueExact();
    }

    static void checkReport(Report r, long sum, int count) {
        require(r.rows().size() == count && detail(r.rows()) == sum, "details");
        require(r.rows().get(0).equals(new Entry(4, "CNY", 810, "original")), "booked fact");
        require(r.totals().equals(Map.of(SELF, sum, new Bucket(11, "CNY"), 100L,
                new Bucket(99, "CNY"), 30L, new Bucket(4, "USD"), 20L)), "all buckets");
    }

    public static void main(String[] args) throws Exception {
        String url = args[0];
        try (var w = connect(url, "wallet_poster", "LAB_POST_PASS");
             var c = connect(url, "wallet_reader", "LAB_DB_PASS")) {
            try (var st = w.createStatement()) {
                st.executeUpdate("""
                    INSERT INTO wallet_entry VALUES
                     (7,4294967303,10,4,'CNY',610,'other account'),
                     (8,7,4294967306,4,'CNY',710,'other tenant'),
                     (9,4294967303,4294967306,4,'CNY',810,'original'),
                     (10,4294967303,4294967306,11,'CNY',100,'partner'),
                     (11,4294967303,4294967306,99,'CNY',30,'unknown'),
                     (12,4294967303,4294967306,4,'USD',20,'USD')
                    """);
            }
            // Deliberate narrowing at the call site, not a JDBC conversion.
            require(grouped(c, (int) TENANT, (int) ACCOUNT).get(SELF) == 500, "negative control");
            for (var t : new long[][] {{7, 10, 500}, {TENANT, 10, 610}, {7, ACCOUNT, 710},
                                        {TENANT, ACCOUNT, 810}}) {
                var result = report(url, t[0], t[1]);
                require(detail(result.rows()) == t[2] && result.totals().get(SELF) == t[2], "scope");
            }
            System.out.println("PASS narrowed=500, exact scopes=500/610/710/810");

            var rows = history(c, TENANT, ACCOUNT);
            post(w, 13, 40);
            require(detail(rows) == 810 && grouped(c, TENANT, ACCOUNT).get(SELF) == 850, "autocommit");
            c.setTransactionIsolation(Connection.TRANSACTION_READ_COMMITTED);
            c.setAutoCommit(false);
            rows = history(c, TENANT, ACCOUNT);
            post(w, 14, 50);
            require(detail(rows) == 850 && grouped(c, TENANT, ACCOUNT).get(SELF) == 900, "RC");
            c.commit();
            System.out.println("CONTROL autocommit=810/850, READ COMMITTED=850/900");

            var frozen = report(url, TENANT, ACCOUNT, () -> post(w, 15, 60));
            checkReport(frozen, 900, 6);
            checkReport(report(url, TENANT, ACCOUNT), 960, 7);
            System.out.println("PASS REPEATABLE READ=900/900, next=960/960");

            // All rows fit BIGINT, but their exact sum temporarily does not.
            post(w, 16, Long.MAX_VALUE);
            try {
                report(url, TENANT, ACCOUNT);
                throw new AssertionError("out-of-range total escaped");
            } catch (ArithmeticException expected) {
                checkReport(frozen, 900, 6);
            }
            post(w, 17, -Long.MAX_VALUE);
            var retried = report(url, TENANT, ACCOUNT);
            checkReport(retried, 960, 9);
            require(retried.rows().get(7).units() == Long.MAX_VALUE
                    && retried.rows().get(8).units() == -Long.MAX_VALUE, "signed entries");
            System.out.println("PASS overflow rejected, retry=960, signed entries retained");
        }
    }
}
