import java.nio.file.Files;
import java.nio.file.Path;
import java.sql.SQLException;
import java.util.HashMap;
import java.util.List;
import java.util.Map;
import java.util.Properties;
import java.util.Set;
import org.apache.ibatis.builder.xml.XMLMapperBuilder;
import org.apache.ibatis.datasource.unpooled.UnpooledDataSource;
import org.apache.ibatis.exceptions.PersistenceException;
import org.apache.ibatis.mapping.Environment;
import org.apache.ibatis.session.Configuration;
import org.apache.ibatis.session.SqlSession;
import org.apache.ibatis.session.SqlSessionFactoryBuilder;
import org.apache.ibatis.transaction.jdbc.JdbcTransactionFactory;

class Verify {
    static Map<String,Object> params(long member, String state, String cash) {
        if (state != null && !Set.of("PENDING","COMPLETED","REVERSED","UNKNOWN").contains(state))
            throw new IllegalArgumentException("invalid state");
        if (cash != null && !Set.of("UNKNOWN","ZERO","POSITIVE").contains(cash))
            throw new IllegalArgumentException("invalid cash filter");
        Map<String,Object> p = new HashMap<>();
        p.put("member",member);
        p.put("state",state);
        p.put("cash",cash);
        return p;
    }

    static void expect(List<Long> actual, Long... expected) {
        if (!actual.equals(List.of(expected)))
            throw new AssertionError("expected " + List.of(expected) + ", got " + actual);
    }

    static List<Long> find(SqlSession session, long member, String state, String cash) {
        return session.selectList("OrderSearch.find", params(member, state, cash));
    }

    static List<Long> old(SqlSession session, String predicate) throws SQLException {
        try (var statement = session.getConnection().createStatement();
             var rows = statement.executeQuery("SELECT id FROM reward_order WHERE member_id=42 AND ("
                                               + predicate + ") ORDER BY id")) {
            var ids = new java.util.ArrayList<Long>();
            while (rows.next()) ids.add(rows.getLong(1));
            return ids;
        }
    }

    public static void main(String[] args) throws Exception {
        var ds = new UnpooledDataSource("com.mysql.cj.jdbc.Driver",
            "jdbc:mysql://127.0.0.1:" + System.getenv("LAB_PORT") + "/settlement_lab",
            "root", System.getenv("LAB_PASSWORD"));
        var properties = new Properties();
        properties.setProperty("sslMode","VERIFY_CA");
        properties.setProperty("trustCertificateKeyStoreUrl",System.getenv("LAB_TRUST"));
        properties.setProperty("trustCertificateKeyStoreType","PKCS12");
        properties.setProperty("trustCertificateKeyStorePassword","fixture-public-ca");
        ds.setDriverProperties(properties);
        var cfg = new Configuration(new Environment("test",new JdbcTransactionFactory(),ds));
        try (var xml = Files.newInputStream(Path.of(args[0]))) {
            new XMLMapperBuilder(xml,cfg,args[0],cfg.getSqlFragments()).parse();
        }
        try (var s = new SqlSessionFactoryBuilder().build(cfg).openSession()) {
            try {
                s.selectList("OrderSearch.broken",params(42,null,"POSITIVE"));
                throw new AssertionError("missing AND should fail");
            } catch (PersistenceException e) {
                if (!(e.getCause() instanceof SQLException sql) || sql.getErrorCode() != 1064)
                    throw e;
                System.out.println("Broken XML: actual MySQL 1064, <where> did not supply AND");
            }
            expect(old(s,"recorded_cash_cents > 0"),4L,5L);
            expect(old(s,"recorded_cash_cents IS NULL"),1L,6L,9L);
            expect(old(s,"recorded_cash_cents IS NULL OR recorded_cash_cents = 0"),1L,2L,3L,6L,8L,9L);
            expect(find(s,42,null,null),1L,2L,3L,4L,5L,6L,8L,9L);
            expect(find(s,42,"PENDING",null),1L,2L);
            expect(find(s,42,"COMPLETED",null),3L,4L,9L);
            expect(find(s,42,"REVERSED",null),5L);
            expect(find(s,42,"UNKNOWN",null),6L,8L);
            expect(find(s,42,null,"ZERO"),2L,3L,8L);
            expect(find(s,42,"COMPLETED","POSITIVE"),4L);
            expect(find(s,42,"COMPLETED","ZERO"),3L);
            expect(find(s,42,"COMPLETED","UNKNOWN"),9L);
            expect(find(s,42,"PENDING","POSITIVE"));
            expect(find(s,99,"COMPLETED","POSITIVE"),7L);
            System.out.println("Pending [1,2]; completed [3,4,9]; reversed [5]; unknown [6,8]");
            System.out.println("Completed + zero [3], completed + positive [4], completed + unknown cash [9]; member 99 only [7]");
        }
    }
}
