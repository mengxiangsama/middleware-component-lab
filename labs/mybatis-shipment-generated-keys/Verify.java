import java.sql.*;
import java.util.*;
import org.apache.ibatis.annotations.Insert;
import org.apache.ibatis.annotations.Options;
import org.apache.ibatis.annotations.Param;
import org.apache.ibatis.exceptions.PersistenceException;
import org.apache.ibatis.mapping.Environment;
import org.apache.ibatis.session.*;
import org.apache.ibatis.transaction.jdbc.JdbcTransactionFactory;
import org.h2.jdbcx.JdbcDataSource;

class Verify {
    public static class Shipment {
        private Long id;
        private final String reference;
        Shipment(String reference) { this.reference = reference; }
        public Long getId() { return id; }
        public void setId(Long generatedId) { id = generatedId; }
        public String getReference() { return reference; }
    }

    public interface Mapper {
        @Insert("INSERT INTO shipment(reference) VALUES (#{reference})")
        @Options(useGeneratedKeys = true, keyProperty = "id", keyColumn = "ID")
        int header(Shipment shipment);

        @Insert("""
            INSERT INTO shipment_line(shipment_id,sku,quantity)
            VALUES(#{shipmentId},#{sku},#{quantity})
            """)
        int line(@Param("shipmentId") Long shipmentId, @Param("sku") String sku,
                 @Param("quantity") int quantity);
    }

    static void check(boolean passes, String message) {
        if (!passes) throw new AssertionError(message);
    }

    static void schema(JdbcDataSource data) throws SQLException {
        try (var conn = data.getConnection(); var s = conn.createStatement()) {
            s.execute("""
                CREATE TABLE shipment (
                   id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
                   reference VARCHAR(30) NOT NULL UNIQUE
                )
                """);
            s.execute("""
                CREATE TABLE shipment_line (
                   shipment_id BIGINT NOT NULL REFERENCES shipment(id),
                   sku VARCHAR(30) NOT NULL,
                   quantity INT NOT NULL CHECK(quantity > 0),
                   PRIMARY KEY(shipment_id, sku)
                )
                """);
        }
    }

    static List<String> lines(JdbcDataSource data) throws SQLException {
        var joined = new ArrayList<String>();
        try (var conn = data.getConnection(); var s = conn.createStatement();
             var rows = s.executeQuery("""
                 SELECT s.reference, l.sku, l.quantity FROM shipment s
                 JOIN shipment_line l ON s.id=l.shipment_id ORDER BY s.reference, l.sku
                 """)) {
            while (rows.next()) joined.add(rows.getString(1) + ":" + rows.getString(2)
                                         + ":" + rows.getInt(3));
        }
        return joined;
    }

    static long headerCount(JdbcDataSource data) throws SQLException {
        try (var conn = data.getConnection(); var s = conn.createStatement();
             var r = s.executeQuery("SELECT COUNT(*) FROM shipment")) {
            r.next();
            return r.getLong(1);
        }
    }

    public static void main(String[] args) throws Exception {
        var data = new JdbcDataSource();
        data.setURL("jdbc:h2:mem:shipmentKeys;DB_CLOSE_DELAY=-1");
        schema(data);
        var config = new Configuration(new Environment("lab", new JdbcTransactionFactory(), data));
        config.addMapper(Mapper.class);
        var factory = new SqlSessionFactoryBuilder().build(config);
        var first = new Shipment("000123");
        var second = new Shipment("000124");
        try (var session = factory.openSession(false)) {
            var m = session.getMapper(Mapper.class);
            check(m.header(first) == 1 && first.getId() != null, "first header has no generated key");
            check(m.header(second) == 1 && second.getId() != null
                  && !first.getId().equals(second.getId()), "headers do not have distinct IDs");
            m.line(second.getId(), "SKU-A", 5);
            m.line(first.getId(), "SKU-A", 2);
            m.line(first.getId(), "SKU-B", 1);
            check(headerCount(data) == 0 && lines(data).isEmpty(), "uncommitted rows were visible");
            session.commit();
        }
        var expected = List.of("000123:SKU-A:2", "000123:SKU-B:1", "000124:SKU-A:5");
        check(lines(data).equals(expected) && headerCount(data) == 2, "wrong shipment relationships");
        var failed = new Shipment("000125");
        try (var session = factory.openSession(false)) {
            var m = session.getMapper(Mapper.class);
            m.header(failed);
            check(failed.getId() != null, "failed candidate did not get a generated key");
            m.line(failed.getId(), "SKU-A", 2);
            try {
                m.line(failed.getId(), "SKU-B", 0);
                throw new AssertionError("invalid quantity accepted");
            } catch (PersistenceException error) {
                check(error.getCause() instanceof SQLException sql && "23513".equals(sql.getSQLState()),
                      "unrelated SQL error: " + error);
                session.rollback();
            }
        }
        // The object can still hold its generated ID after rollback; success is the database commit.
        check(failed.getId() != null && headerCount(data) == 2 && lines(data).equals(expected),
              "rolled-back ID was treated as a committed shipment");
        var batchA = new Shipment("000126");
        var batchB = new Shipment("000127");
        try (var session = factory.openSession(ExecutorType.BATCH, false)) {
            var m = session.getMapper(Mapper.class);
            m.header(batchA);
            m.header(batchB);
            check(batchA.getId() == null && batchB.getId() == null, "unexpected pre-flush key");
            session.flushStatements();
            check(batchA.getId() != null && batchB.getId() != null
                  && !batchA.getId().equals(batchB.getId()), "header batch keys not assigned");
            check(headerCount(data) == 2, "flush is not commit");
            m.line(batchB.getId(), "SKU-Z", 4);
            m.line(batchA.getId(), "SKU-Z", 3);
            session.commit();
        }
        var withBatch = new ArrayList<>(expected);
        withBatch.addAll(List.of("000126:SKU-Z:3", "000127:SKU-Z:4"));
        check(headerCount(data) == 4 && lines(data).equals(withBatch), "batch associations incorrect");
        try (var conn = data.getConnection(); var s = conn.createStatement()) {
            s.execute("SHUTDOWN");
        }
        System.out.println("two generated header IDs; three lines correctly joined; failed header and first line rolled back; BATCH keys assigned at flush, not yet visible");
    }
}
