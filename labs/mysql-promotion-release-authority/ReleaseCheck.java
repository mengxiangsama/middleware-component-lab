import java.math.BigDecimal;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.security.MessageDigest;
import java.sql.Connection;
import java.util.Arrays;
import java.util.Map;

public final class ReleaseCheck {
    private static final String DB = "promotion_lab";
    private static final String KEY = "promotion:id-ID";
    private static final String FORMAT = "{0} sampai {1}; minimum {2,number,#,##0.00}; sisa {3,number,#,##0.00}";
    record Approved(long revision, byte[] hash, byte[] body) {}

    static byte[] bundle(String prefix) {
        return ("banner=" + prefix + " " + FORMAT + "\ndetail=" + prefix + " " + FORMAT + "\n")
                .getBytes(StandardCharsets.UTF_8);
    }

    static byte[] sha(byte[] body) throws Exception {
        return MessageDigest.getInstance("SHA-256").digest(body);
    }

    static Verify.Templates validate(byte[] body) throws Exception {
        Verify.Templates templates = new Verify.Templates();
        templates.apply(new String(body, StandardCharsets.UTF_8));
        return templates;
    }

    static Approved read(Connection c, String key, boolean lock) throws Exception {
        try (var q = c.prepareStatement("SELECT revision,digest,body FROM approved WHERE scope=?"
                + (lock ? " FOR UPDATE" : ""))) {
            q.setString(1, key);
            try (var rows = q.executeQuery()) {
                return rows.next() ? new Approved(rows.getLong(1), rows.getBytes(2), rows.getBytes(3)) : null;
            }
        }
    }

    static String publish(Connection c, long revision, byte[] body) throws Exception {
        validate(body); // Independent authorized publisher; validation alone is not authority.
        var fingerprint = sha(body);
        c.setAutoCommit(false);
        try {
            Approved current = read(c, KEY, true);
            if (current == null) throw new IllegalStateException("scope not provisioned");
            if (revision <= current.revision()) {
                c.rollback();
                if (revision < current.revision()) return "OLD";
                return Arrays.equals(fingerprint, current.hash()) ? "REPLAY" : "CONFLICT";
            }
            try (var q = c.prepareStatement("UPDATE approved SET revision=?,digest=?,body=? WHERE scope=?")) {
                q.setLong(1, revision); q.setBytes(2, fingerprint); q.setBytes(3, body); q.setString(4, KEY);
                check(q.executeUpdate() == 1, "publish row count");
            }
            c.commit();
            return "APPLIED";
        } finally {
            c.rollback();
            c.setAutoCommit(true);
        }
    }

    static Map<String, String> cold(Connection c, String key, long cacheRev, byte[] cache) throws Exception {
        Approved trusted = read(c, key, false);
        if (trusted == null || !Arrays.equals(trusted.hash(), sha(trusted.body())))
            return Map.of(); // No safe authority, withhold promotional notice.
        var chosen = cacheRev == trusted.revision() && Arrays.equals(sha(cache), trusted.hash())
                ? cache : trusted.body();
        return validate(chosen).render(new Verify.Notice("10:00", "20:00",
                new BigDecimal("1234.50"), new BigDecimal("12.34")));
    }

    static void check(boolean ok, String description) {
        if (!ok) throw new AssertionError(description);
    }

    public static void main(String[] args) throws Exception {
        Path cache = Path.of(args[1]);
        if ("publish".equals(args[0])) {
            try (var c = StockCheckout.connect(""); var s = c.createStatement()) {
                try (var version = s.executeQuery("SELECT VERSION()")) {
                    check(version.next() && version.getString(1).equals("8.0.46"), "MySQL version");
                }
                try (var tls = s.executeQuery("SHOW SESSION STATUS LIKE 'Ssl_cipher'")) {
                    check(tls.next() && !tls.getString(2).isEmpty(), "no JDBC TLS");
                }
                s.execute("CREATE DATABASE " + DB);
                s.execute("USE " + DB);
                s.execute("CREATE TABLE approved(scope VARCHAR(64) CHARACTER SET ascii COLLATE ascii_bin PRIMARY KEY,"
                        + " revision BIGINT NOT NULL, digest BINARY(32) NOT NULL, body BLOB NOT NULL) ENGINE=InnoDB");
                byte[] v3 = bundle("v3");
                validate(v3);
                try (var insert = c.prepareStatement("INSERT INTO approved VALUES (?,3,?,?)")) {
                    insert.setString(1, KEY); insert.setBytes(2, sha(v3)); insert.setBytes(3, v3);
                    check(insert.executeUpdate() == 1, "initial approved version");
                }
                Files.write(cache, v3); // Model restoring a previously valid backup after v4 publishes.
                byte[] v4 = bundle("v4");
                check(publish(c, 4, v4).equals("APPLIED"), "v4 publish");
                check(publish(c, 3, v3).equals("OLD"), "lower release rejected");
                check(publish(c, 4, v4).equals("REPLAY"), "same release idempotent");
                check(publish(c, 4, bundle("other-v4")).equals("CONFLICT"), "same revision mismatch");
                try {
                    publish(c, 5, "banner=broken\n".getBytes(StandardCharsets.UTF_8));
                    throw new AssertionError("bad template was published");
                } catch (IllegalArgumentException expected) {
                    check(read(c, KEY, false).revision() == 4, "bad release did not advance authority");
                }
                System.out.println("MySQL v4 approved; lower, same-revision conflict and invalid v5 rejected");
            }
        } else {
            try (var c = StockCheckout.connect(DB)) {
                var expected = "v4 10:00 sampai 20:00; minimum 1.234,50; sisa 12,34";
                var notices = Map.of("banner", expected, "detail", expected);
                check(validate(Files.readAllBytes(cache)).render(new Verify.Notice("10:00", "20:00",
                        new BigDecimal("1234.50"), new BigDecimal("12.34"))).get("banner").startsWith("v3"),
                        "restored cache must be valid old content");
                check(cold(c, KEY, 3, Files.readAllBytes(cache)).equals(notices), "stale cache must not render");
                check(cold(c, KEY, 4, bundle("other-v4")).equals(notices), "cache digest must match");
                check(cold(c, KEY, 4, bundle("v4")).equals(notices), "exact cache is accepted");
                check(cold(c, "unprovisioned:id-ID", 3, bundle("v3")).isEmpty(), "missing approval must not render");
                System.out.println("fresh JVM: valid old file and changed same version do not render; " + expected);
                System.out.println("missing release authority withholds both notices");
            }
        }
    }
}
