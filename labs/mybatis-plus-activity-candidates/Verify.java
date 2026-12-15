import com.baomidou.mybatisplus.annotation.IdType;
import com.baomidou.mybatisplus.annotation.TableId;
import com.baomidou.mybatisplus.annotation.TableName;
import com.baomidou.mybatisplus.core.MybatisConfiguration;
import com.baomidou.mybatisplus.core.MybatisSqlSessionFactoryBuilder;
import com.baomidou.mybatisplus.core.conditions.query.QueryWrapper;
import com.baomidou.mybatisplus.core.mapper.BaseMapper;
import java.util.List;
import java.util.Properties;
import org.apache.ibatis.datasource.unpooled.UnpooledDataSource;
import org.apache.ibatis.mapping.Environment;
import org.apache.ibatis.transaction.jdbc.JdbcTransactionFactory;

class Verify {
    @TableName("compose_gift")
    public static class Gift {
        @TableId(type = IdType.INPUT)
        private Long id;
        public Long getId() { return id; }
        public void setId(Long id) { this.id = id; }
    }

    public interface GiftMapper extends BaseMapper<Gift> {}

    static QueryWrapper<Gift> active(long nowMillis) {
        return new QueryWrapper<Gift>()
            .eq("enabled", 1).le("start_ms", nowMillis)
            .and(q -> q.isNull("end_ms").or().ge("end_ms", nowMillis))
            .orderByAsc("id");
    }

    // Negative control: a false condition intentionally drops the IN clause.
    static List<Long> oldSearch(GiftMapper mapper, long now, List<Long> ids) {
        return ids(mapper.selectList(active(now).in(!ids.isEmpty(), "id", ids)));
    }

    static List<Long> browse(GiftMapper mapper, long now) {
        return ids(mapper.selectList(active(now)));
    }

    static List<Long> restricted(GiftMapper mapper, long now, List<Long> resolved) {
        var candidates = List.copyOf(resolved); // null is a caller error, not a browse request
        if (candidates.isEmpty()) return List.of();
        return ids(mapper.selectList(active(now).in("id", candidates)));
    }

    static List<Long> ids(List<Gift> gifts) {
        return gifts.stream().map(Gift::getId).toList();
    }

    static void expect(List<Long> actual, Long... expected) {
        if (!List.of(expected).equals(actual))
            throw new AssertionError("expected " + List.of(expected) + ", actual " + actual);
    }

    static UnpooledDataSource dataSource() {
        var jdbc = new Properties();
        jdbc.setProperty("user", "root"); // isolated, randomized lab only
        jdbc.setProperty("password", System.getenv("LAB_JDBC_PASSWORD"));
        jdbc.setProperty("sslMode", "VERIFY_CA");
        jdbc.setProperty("trustCertificateKeyStoreUrl", System.getenv("LAB_JDBC_TRUST"));
        jdbc.setProperty("trustCertificateKeyStoreType", "PKCS12");
        jdbc.setProperty("trustCertificateKeyStorePassword", System.getenv("LAB_JDBC_TRUST_PASSWORD"));
        jdbc.setProperty("useServerPrepStmts", "true");
        jdbc.setProperty("emulateUnsupportedPstmts", "false");
        return new UnpooledDataSource("com.mysql.cj.jdbc.Driver",
            "jdbc:mysql://127.0.0.1:" + System.getenv("LAB_JDBC_PORT") + "/compose_lab", jdbc);
    }

    static org.apache.ibatis.session.SqlSessionFactory factory(javax.sql.DataSource ds) {
        var config = new MybatisConfiguration(new Environment("fixture", new JdbcTransactionFactory(), ds));
        config.addMapper(GiftMapper.class);
        return new MybatisSqlSessionFactoryBuilder().build(config);
    }

    public static void main(String[] args) {
        long now = 1_800_000_000_000L; // fixed synthetic millisecond clock
        try (var session = factory(dataSource()).openSession()) {
            var mapper = session.getMapper(GiftMapper.class);
            expect(oldSearch(mapper, now, List.of()), 101L, 102L, 106L);
            expect(browse(mapper, now), 101L, 102L, 106L);
            expect(restricted(mapper, now, List.of()));
            expect(restricted(null, now, List.of())); // no mapper call is possible
            expect(restricted(mapper, now, List.of(102L, 102L, 103L, 104L, 105L, 999L)), 102L);
            expect(restricted(mapper, now, List.of(101L, 102L, 106L)), 101L, 102L, 106L);
            expect(restricted(mapper, now, List.of(103L, 104L, 105L, 999L)));
            try {
                restricted(mapper, now, null);
                throw new AssertionError("unavailable candidates must not become unrestricted");
            } catch (NullPointerException expected) {
                // Application should distinguish lookup failure from an actual empty result.
            }
        }
        System.out.println("MyBatis-Plus/MySQL: old empty -> [101,102,106]; browse -> [101,102,106]");
        System.out.println("explicit empty -> [] before mapper; scoped nonempty -> [102]");
        System.out.println("start/end equality and null end included; expired/future/disabled excluded");
    }
}
