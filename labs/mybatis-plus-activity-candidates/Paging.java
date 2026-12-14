import com.baomidou.mybatisplus.annotation.DbType;
import com.baomidou.mybatisplus.core.MybatisConfiguration;
import com.baomidou.mybatisplus.core.MybatisSqlSessionFactoryBuilder;
import com.baomidou.mybatisplus.extension.plugins.MybatisPlusInterceptor;
import com.baomidou.mybatisplus.extension.plugins.inner.PaginationInnerInterceptor;
import com.baomidou.mybatisplus.extension.plugins.pagination.Page;
import java.sql.Connection;
import java.sql.SQLException;
import java.sql.Statement;
import java.util.ArrayList;
import java.util.List;
import java.util.Locale;
import java.util.Objects;
import java.util.function.Supplier;
import javax.sql.DataSource;
import org.apache.ibatis.executor.statement.StatementHandler;
import org.apache.ibatis.mapping.Environment;
import org.apache.ibatis.plugin.Interceptor;
import org.apache.ibatis.plugin.Intercepts;
import org.apache.ibatis.plugin.Invocation;
import org.apache.ibatis.plugin.Signature;
import org.apache.ibatis.session.ResultHandler;
import org.apache.ibatis.session.SqlSession;
import org.apache.ibatis.session.SqlSessionFactory;
import org.apache.ibatis.session.TransactionIsolationLevel;
import org.apache.ibatis.transaction.jdbc.JdbcTransactionFactory;

/** Candidate-only paging. The trace and the independent writer are test fixtures. */
class Paging {
    static final int MAX_SIZE = 100;
    static final long NOW = 1_800_000_000_000L;
    static final List<Long> TWO = List.of(101L, 102L);
    record Slice(long page, long total, List<Long> ids) {}

    static Slice restrictedPage(SqlSessionFactory sessions, long now, List<Long> resolved,
                                int number, int size) {
        return select(() -> sessions.openSession(TransactionIsolationLevel.REPEATABLE_READ),
                now, resolved, number, size);
    }

    // Delay opening a session until the candidate result and bounds have been checked.
    static Slice select(Supplier<SqlSession> open, long now, List<Long> resolved,
                        int number, int size) {
        if (number < 1 || size < 1 || size > MAX_SIZE) {
            throw new IllegalArgumentException("invalid page bounds");
        }
        if (resolved == null) throw new IllegalStateException("candidate lookup unavailable");
        var candidates = List.copyOf(resolved);
        if (candidates.isEmpty()) return new Slice(number, 0, List.of());
        try (var session = open.get()) {
            var page = new Page<Verify.Gift>(number, size);
            var mapper = session.getMapper(Verify.GiftMapper.class);
            mapper.selectPage(page, Verify.active(now).in("id", candidates));
            var result = new Slice(page.getCurrent(), page.getTotal(), Verify.ids(page.getRecords()));
            session.commit(true);
            return result;
        }
    }

    static SqlSessionFactory factory(DataSource ds, Trace trace, boolean paging) {
        var cfg = new MybatisConfiguration(new Environment("fixture", new JdbcTransactionFactory(), ds));
        if (trace != null) cfg.addInterceptor(trace); // Tests only.
        if (paging) {
            var pagination = new PaginationInnerInterceptor(DbType.MYSQL);
            pagination.setOverflow(false);
            pagination.setMaxLimit((long) MAX_SIZE);
            var plugin = new MybatisPlusInterceptor();
            plugin.addInnerInterceptor(pagination);
            cfg.addInterceptor(plugin);
        }
        cfg.addMapper(Verify.GiftMapper.class);
        return new MybatisSqlSessionFactoryBuilder().build(cfg);
    }

    static void equal(Object actual, Object expected) {
        if (!Objects.equals(actual, expected)) {
            throw new AssertionError("expected " + expected + ", got " + actual);
        }
    }

    static void change(DataSource ds, boolean enable) throws SQLException {
        try (var writer = ds.getConnection()) {
            writer.setAutoCommit(false);
            try (var ps = writer.prepareStatement(
                    "UPDATE compose_gift SET enabled=? WHERE id=102 AND enabled=?")) {
                ps.setInt(1, enable ? 1 : 0);
                ps.setInt(2, enable ? 0 : 1);
                equal(ps.executeUpdate(), 1);
                writer.commit();
            }
        }
    }

    // Intercept executed statements, not just generated SQL. The count has returned when
    // we commit the delisting on another connection. No timers or mocked mapper results.
    @Intercepts(@Signature(type = StatementHandler.class, method = "query",
            args = {Statement.class, ResultHandler.class}))
    public static class Trace implements Interceptor {
        final List<String> calls = new ArrayList<>();
        Connection reader;
        int expectedIsolation;
        boolean expectedAuto;
        DataSource hideAfterCount;

        @Override public Object intercept(Invocation invocation) throws Throwable {
            var handler = (StatementHandler) invocation.getTarget();
            var sql = handler.getBoundSql().getSql().toUpperCase(Locale.ROOT).replaceAll("\\s+", " ");
            var statement = (Statement) invocation.getArgs()[0];
            Connection c = statement.getConnection();
            if (reader == null) reader = c;
            equal(c == reader, true);
            equal(c.getTransactionIsolation(), expectedIsolation);
            equal(c.getAutoCommit(), expectedAuto);
            equal(sql.contains(" IN (") && sql.contains("ENABLED") && sql.contains("START_MS")
                    && sql.contains("END_MS"), true);
            boolean count = sql.startsWith("SELECT COUNT(");
            if (!count) equal(sql.contains("ORDER BY ID ASC"), true);
            var rows = (List<?>) invocation.proceed();
            calls.add(count ? "COUNT" : sql.contains(" LIMIT ") ? "LIMIT" : "ALL");
            if (count && hideAfterCount != null) {
                equal(calls, List.of("COUNT"));
                equal(rows, List.of(2L));
                change(hideAfterCount, false);
                hideAfterCount = null;
                calls.add("COMMIT");
            }
            return rows;
        }
    }

    static Slice request(SqlSessionFactory sessions, Trace trace, List<Long> candidates,
                         int number, int size, int isolation, boolean auto) throws SQLException {
        trace.calls.clear();
        trace.expectedIsolation = isolation;
        trace.expectedAuto = auto;
        try {
            if (auto) {
                // This isolated MySQL instance defaults to RR. Trace checks it at both reads.
                return select(() -> sessions.openSession(true), NOW, candidates, number, size);
            }
            if (isolation == RC) {
                return select(() -> sessions.openSession(TransactionIsolationLevel.READ_COMMITTED),
                        NOW, candidates, number, size);
            }
            return restrictedPage(sessions, NOW, candidates, number, size);
        } finally {
            trace.reader = null;
        }
    }

    static final int RR = Connection.TRANSACTION_REPEATABLE_READ;
    static final int RC = Connection.TRANSACTION_READ_COMMITTED;

    static void race(DataSource ds, SqlSessionFactory sessions, Trace trace,
                     int isolation, boolean auto, String name) throws SQLException {
        trace.hideAfterCount = ds;
        var result = request(sessions, trace, TWO, 2, 1, isolation, auto);
        equal(trace.calls, List.of("COUNT", "COMMIT", "LIMIT"));
        equal(trace.hideAfterCount, null);
        var expected = isolation == RR && !auto ? List.of(102L) : List.<Long>of();
        equal(result, new Slice(2, 2, expected));
        // A fresh request sees 102 gone. Overflow must not silently return page one.
        equal(request(sessions, trace, TWO, 2, 1, RR, false), new Slice(2, 1, List.of()));
        equal(trace.calls, List.of("COUNT"));
        equal(request(sessions, trace, TWO, 1, 1, RR, false), new Slice(1, 1, List.of(101L)));
        equal(trace.calls, List.of("COUNT", "LIMIT"));
        change(ds, true);
        System.out.println("PASS " + name + " count=2 -> disable 102 committed -> page2="
                + result.ids() + "; fresh page2=1/[] page1=1/[101]");
    }

    public static void main(String[] args) throws SQLException {
        var ds = Verify.dataSource();
        var trace = new Trace();
        var without = factory(ds, trace, false);
        equal(request(without, trace, TWO, 2, 1, RR, false), new Slice(2, 0, TWO));
        equal(trace.calls, List.of("ALL"));
        System.out.println("PASS no plugin: page2 size=1 -> total=0 records=[101, 102], no LIMIT");

        var sessions = factory(ds, trace, true);
        equal(request(sessions, trace, List.of(), 2, 1, RR, false), new Slice(2, 0, List.of()));
        equal(trace.calls, List.of());
        equal(restrictedPage(null, NOW, List.of(), 2, 1), new Slice(2, 0, List.of()));
        try {
            restrictedPage(null, NOW, null, 1, 1);
            throw new AssertionError("missing candidate response accepted");
        } catch (IllegalStateException expected) {
            equal(expected.getMessage(), "candidate lookup unavailable");
        }
        for (int[] bounds : new int[][]{{0, 1}, {1, 0}, {1, -1}, {1, 101}}) {
            try {
                restrictedPage(null, NOW, TWO, bounds[0], bounds[1]);
                throw new AssertionError("invalid page bounds accepted");
            } catch (IllegalArgumentException expected) {
                equal(expected.getMessage(), "invalid page bounds");
            }
        }
        System.out.println("PASS empty: total=0 records=[] no session; missing candidates or bad bounds rejected");

        equal(request(sessions, trace, List.of(103L, 104L, 105L, 999L), 1, 1, RR, false),
                new Slice(1, 0, List.of()));
        equal(trace.calls, List.of("COUNT"));
        var mixed = List.of(106L, 102L, 102L, 103L, 104L, 105L, 999L);
        equal(request(sessions, trace, mixed, 1, 1, RR, false), new Slice(1, 2, List.of(102L)));
        equal(trace.calls, List.of("COUNT", "LIMIT"));
        equal(request(sessions, trace, mixed, 2, 1, RR, false), new Slice(2, 2, List.of(106L)));
        equal(trace.calls, List.of("COUNT", "LIMIT"));
        equal(request(sessions, trace, mixed, 3, 1, RR, false), new Slice(3, 2, List.of()));
        equal(trace.calls, List.of("COUNT"));
        System.out.println("PASS no intersection: COUNT only 0/[]; pages 2/[102], 2/[106], 2/[]");

        race(ds, sessions, trace, RC, false, "RC transaction");
        race(ds, sessions, trace, RR, true, "RR auto-commit");
        race(ds, sessions, trace, RR, false, "RR transaction");
    }
}
