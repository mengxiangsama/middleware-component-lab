import java.sql.Connection;
import java.sql.DriverManager;
import java.sql.SQLException;
import java.util.UUID;

class Verify {
    static void setup(Connection conn, int units) throws SQLException {
        try (var stmt = conn.createStatement()) {
            stmt.execute("CREATE TABLE shipment (tracking VARCHAR(10) PRIMARY KEY, units INTEGER NOT NULL)");
        }
        try (var stmt = conn.prepareStatement("INSERT INTO shipment VALUES (?, ?)")) {
            stmt.setString(1, "000021");
            stmt.setInt(2, units);
            stmt.executeUpdate();
        }
    }

    static void verify(Connection conn, int expected) throws SQLException {
        try (var stmt = conn.prepareStatement("SELECT units FROM shipment WHERE tracking=?")) {
            stmt.setString(1, "000021");
            try (var rows = stmt.executeQuery()) {
                if (!rows.next() || rows.getInt(1) != expected || rows.next()) throw new AssertionError(expected);
            }
        }
    }

    static void notPresent(String url) throws SQLException {
        try (var _conn = DriverManager.getConnection(url + ";IFEXISTS=TRUE", "sa", "")) {
            throw new AssertionError("fixture should no longer exist");
        } catch (SQLException error) {
            if (error.getErrorCode() != 90146) throw error; // DATABASE_NOT_FOUND_WITH_IF_EXISTS_1
        }
    }

    public static void main(String[] args) throws SQLException {
        String first = "jdbc:h2:mem:normal_" + UUID.randomUUID().toString().replace("-", "");
        try (var anchor = DriverManager.getConnection(first, "sa", "")) {
            setup(anchor, 2);
            try (var reader = DriverManager.getConnection(first + ";IFEXISTS=TRUE", "sa", "")) {
                verify(reader, 2);
            }
        }
        notPresent(first);
        String persistent = "jdbc:h2:mem:suite_" + UUID.randomUUID().toString().replace("-", "");
        try (var writer = DriverManager.getConnection(persistent + ";DB_CLOSE_DELAY=-1", "sa", "")) {
            System.out.println("H2 " + writer.getMetaData().getDatabaseProductVersion());
            setup(writer, 7);
        }
        try (var checker = DriverManager.getConnection(persistent + ";IFEXISTS=TRUE", "sa", "")) {
            try {
                verify(checker, 7);
            } finally {
                try (var stmt = checker.createStatement()) {
                    stmt.execute("SHUTDOWN");
                }
            }
        }
        notPresent(persistent);
        System.out.println("overlap shares fixture; default last close deletes it; delay=-1 retains 7 across reconnect; SHUTDOWN deletes");
    }
}
