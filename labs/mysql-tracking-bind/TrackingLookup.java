import java.io.BufferedReader;
import java.io.InputStreamReader;
import java.nio.charset.StandardCharsets;
import java.sql.*;
import java.util.*;

class TrackingLookup {
    private static final String SQL = "SELECT code FROM lab.shipment WHERE account_id=? AND code=? ORDER BY code";

    static void require(boolean ok, String reason) {
        if (!ok) throw new AssertionError(reason);
    }
    static List<String> query(Connection db, Object value) throws SQLException {
        try (PreparedStatement ps = db.prepareStatement(SQL)) {
            ps.setInt(1, 1);
            if (value instanceof Long n) ps.setLong(2, n);
            else ps.setString(2, (String)value);
            try (ResultSet rs = ps.executeQuery()) {
                var result = new ArrayList<String>();
                while (rs.next()) result.add(rs.getString(1));
                return result;
            }
        }
    }
    static void verify(Connection db, boolean serverPrep) throws SQLException {
        var numberLeading = query(db, 42L);
        var numberLarge = query(db, 9007199254740992L);
        var exactLeading = query(db, "000042");
        var exactLarge = query(db, "9007199254740993");
        require(exactLeading.equals(List.of("000042")), "text leading zeros lost " + exactLeading);
        require(exactLarge.equals(List.of("9007199254740993")), "neighbor incorrectly matched " + exactLarge);
        require(query(db, "9007199254740992").equals(List.of("9007199254740992")), "other code missing");
        require(query(db, "42").equals(List.of("42")), "account-scoped lookup changed");
        require(query(db, "9007199254740994").isEmpty(), "missing code matched");
        require(numberLeading.equals(List.of("000042","42")), "numeric leading fixture " + numberLeading);
        require(numberLarge.equals(List.of("9007199254740992","9007199254740993")), "numeric big fixture " + numberLarge);
        System.out.printf("serverPrep=%b: setLong 42 -> %s; setLong 9007199254740992 -> %s%n",
                          serverPrep, numberLeading, numberLarge);
        System.out.printf("serverPrep=%b: setString exact -> %s and %s; other account excluded%n",
                          serverPrep, exactLeading, exactLarge);
    }
    public static void main(String[] args) throws Exception {
        var password = new BufferedReader(new InputStreamReader(System.in, StandardCharsets.UTF_8)).readLine();
        require(password != null, "missing test database password");
        for (boolean server : new boolean[]{false,true}) {
            var props = new Properties();
            props.setProperty("user", "tracking_lookup");
            props.setProperty("password", password);
            props.setProperty("sslMode", "VERIFY_CA");
            props.setProperty("trustCertificateKeyStoreUrl", args[1]);
            props.setProperty("trustCertificateKeyStoreType", "PKCS12");
            props.setProperty("trustCertificateKeyStorePassword", "local-fixture-ca");
            props.setProperty("fallbackToSystemTrustStore", "false");
            props.setProperty("useServerPrepStmts", Boolean.toString(server));
            props.setProperty("emulateUnsupportedPstmts", "false");
            try (var db = DriverManager.getConnection("jdbc:mysql://127.0.0.1:" + args[0] + "/lab", props)) {
                require(db.getMetaData().getDatabaseProductVersion().equals("8.0.46"), "wrong DB version");
                if (server) {
                    try (var statement = db.createStatement();
                         var rs = statement.executeQuery("SHOW SESSION STATUS LIKE 'Com_stmt_execute'")) {
                        require(rs.next() && rs.getInt(2) == 0, "unexpected startup execute count");
                    }
                }
                verify(db, server);
                if (server) {
                    try (var statement = db.createStatement();
                         var rs = statement.executeQuery("SHOW SESSION STATUS LIKE 'Com_stmt_execute'")) {
                        require(rs.next() && rs.getInt(2) >= 7, "server-side prepared statements did not execute");
                    }
                }
            }
        }
    }
}
