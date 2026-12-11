import java.nio.charset.StandardCharsets;
import java.sql.Connection;
import java.sql.DriverManager;
import java.util.ArrayList;
import java.util.List;
import java.util.Properties;
import java.util.concurrent.TimeUnit;
import tools.jackson.databind.JsonNode;
import tools.jackson.databind.json.JsonMapper;

class Verify {
    record NumericRow(long boxId, String functionName, long visits, long paidCents) {}
    record TextRow(String boxId, String functionName, long visits, long paidCents) {}
    static final long A = 9007199254740992L, B = 9007199254740993L;
    static final JsonMapper JSON = JsonMapper.builder().build();

    static void check(boolean ok, String message) {
        if (!ok) throw new AssertionError(message);
    }

    static Connection db() throws Exception {
        var properties = new Properties();
        properties.setProperty("user", "root");
        properties.setProperty("password", System.getenv("LAB_JDBC_PASSWORD"));
        properties.setProperty("sslMode", "VERIFY_CA");
        properties.setProperty("trustCertificateKeyStoreUrl", System.getenv("LAB_JDBC_TRUST"));
        properties.setProperty("trustCertificateKeyStoreType", "PKCS12");
        properties.setProperty("trustCertificateKeyStorePassword", System.getenv("LAB_JDBC_TRUST_PASSWORD"));
        properties.setProperty("connectTimeout", "2500");
        properties.setProperty("socketTimeout", "8000");
        properties.setProperty("useServerPrepStmts", "true");
        return DriverManager.getConnection("jdbc:mysql://127.0.0.1:" + System.getenv("LAB_JDBC_PORT") + "/", properties);
    }

    static long parseExact(JsonNode field) {
        if (!field.isString() || !field.asString().matches("[1-9][0-9]{0,18}")) {
            throw new IllegalArgumentException("expected a canonical positive decimal string");
        }
        return Long.parseLong(field.asString()); // Rejects values out of the signed BIGINT range.
    }

    static List<Long> follow(Connection conn, JsonNode clicks) throws Exception {
        var amounts = new ArrayList<Long>();
        // Shop ID is trusted fixture scope, not a value supplied by the client.
        try (var query = conn.prepareStatement("SELECT paid_cents FROM box_stats WHERE shop_id=? AND box_id=?")) {
            query.setLong(1, 1L);
            for (var click : clicks) {
                query.setLong(2, parseExact(click.path("boxId")));
                try (var rs = query.executeQuery()) {
                    check(rs.next(), "box not found");
                    amounts.add(rs.getLong(1));
                    check(!rs.next(), "identity was not unique");
                }
            }
        }
        return amounts;
    }

    static JsonNode simulateClient(String script, byte[] response) throws Exception {
        var proc = new ProcessBuilder("node", script).redirectError(ProcessBuilder.Redirect.INHERIT).start();
        try {
            try (var in = proc.getOutputStream()) { in.write(response); }
            check(proc.waitFor(12, TimeUnit.SECONDS), "JavaScript client timeout");
            check(proc.exitValue() == 0, "JavaScript client failed");
            return JSON.readTree(proc.getInputStream().readAllBytes());
        } finally {
            if (proc.isAlive()) proc.destroyForcibly();
        }
    }

    public static void main(String[] args) throws Exception {
        try (var conn = db(); var stmt = conn.createStatement()) {
            check(conn.getMetaData().getDatabaseProductVersion().startsWith("8.0.46"), "wrong MySQL version");
            try (var rs = stmt.executeQuery("SHOW SESSION STATUS LIKE 'Ssl_cipher'")) {
                check(rs.next() && !rs.getString(2).isEmpty(), "TLS not active");
            }
            stmt.execute("CREATE DATABASE drilldown_fixture");
            stmt.execute("USE drilldown_fixture");
            stmt.execute("""
                CREATE TABLE box_stats (
                  shop_id BIGINT NOT NULL, box_id BIGINT NOT NULL, function_name VARCHAR(32) NOT NULL,
                  visits BIGINT NOT NULL, paid_cents BIGINT NOT NULL, PRIMARY KEY (shop_id, box_id)
                ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
                """);
            try (var insert = conn.prepareStatement("INSERT INTO box_stats VALUES (?,?,?,?,?)")) {
                for (long[] fixture : new long[][]{{1,A,3,110},{1,B,5,220},{2,A,70,9000}}) {
                    insert.setLong(1,fixture[0]); insert.setLong(2,fixture[1]); insert.setString(3,"箱子详情");
                    insert.setLong(4,fixture[2]); insert.setLong(5,fixture[3]); insert.executeUpdate();
                }
            }
            var numbers = new ArrayList<NumericRow>();
            var strings = new ArrayList<TextRow>();
            try (var rs = stmt.executeQuery(
                    "SELECT box_id,function_name,visits,paid_cents FROM box_stats WHERE shop_id=1 ORDER BY box_id")) {
                while (rs.next()) {
                    var row = new NumericRow(rs.getLong(1),rs.getString(2),rs.getLong(3),rs.getLong(4));
                    numbers.add(row);
                    strings.add(new TextRow(Long.toString(row.boxId()),row.functionName(),row.visits(),row.paidCents()));
                }
            }
            check(numbers.stream().map(NumericRow::boxId).toList().equals(List.of(A,B)), "JDBC did not preserve IDs");
            var badWire = JSON.writeValueAsBytes(numbers);
            var safeWire = JSON.writeValueAsBytes(strings);
            check(new String(badWire, StandardCharsets.UTF_8).contains("\"boxId\":9007199254740993"), "missing exact numeric token");
            check(new String(safeWire, StandardCharsets.UTF_8).contains("\"boxId\":\"9007199254740993\""), "expected string token");
            var wrongClicks = simulateClient(args[0], badWire);
            var rightClicks = simulateClient(args[0], safeWire);
            check(wrongClicks.path("distinctKeys").asInt() == 1, "numeric keys did not collide");
            check(rightClicks.path("distinctKeys").asInt() == 2, "string keys did not survive");
            check(follow(conn, wrongClicks.path("clicks")).equals(List.of(110L,110L)), "missing wrong-row control");
            check(follow(conn, rightClicks.path("clicks")).equals(List.of(110L,220L)), "wrong exact drilldown results");
            for (var bad : List.of("{}", "{\"boxId\":null}", "{\"boxId\":9007199254740993}",
                    "{\"boxId\":\"1e2\"}", "{\"boxId\":\"001\"}", "{\"boxId\":\"9223372036854775808\"}")) {
                try {
                    parseExact(JSON.readTree(bad).path("boxId"));
                    throw new AssertionError("accepted invalid payload " + bad);
                } catch (IllegalArgumentException expected) {}
            }
            check(parseExact(JSON.readTree("\"9223372036854775807\"")) == Long.MAX_VALUE, "signed limit truncated");
            System.out.println("Connector/J " + conn.getMetaData().getDriverVersion()
                                + "; Jackson " + JSON.version() + "; Node " + rightClicks.path("engine").asString());
            System.out.println("JDBC read two exact BIGINT IDs; numeric JSON -> 1 key -> MySQL cents [110,110]");
            System.out.println("string JSON -> 2 keys -> MySQL cents [110,220], one function group, 330 cents overall");
            System.out.println("invalid ID payloads rejected; native setLong binding and verified MySQL CA");
        }
    }
}
