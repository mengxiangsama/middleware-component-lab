import java.sql.Connection;
import java.sql.SQLException;
import java.util.ArrayList;
import java.util.List;
import java.util.Properties;
import javax.sql.DataSource;
import org.springframework.aop.support.AopUtils;
import org.springframework.context.annotation.AnnotationConfigApplicationContext;
import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Configuration;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.jdbc.datasource.DataSourceTransactionManager;
import org.springframework.jdbc.datasource.DriverManagerDataSource;
import org.springframework.transaction.PlatformTransactionManager;
import org.springframework.transaction.annotation.EnableTransactionManagement;
import org.springframework.transaction.annotation.Propagation;
import org.springframework.transaction.annotation.Transactional;
import org.springframework.transaction.event.TransactionPhase;
import org.springframework.transaction.event.TransactionalEventListener;
import org.springframework.transaction.support.TransactionTemplate;

public class AfterCommitVerify {
    record Published(int boxId, int revision, boolean useNewTx, long publisherConnection) {}
    record Attempt(int boxId, String mode, long connection, int touched) {}

    public static class AuditWriter {
        private final JdbcTemplate jdbc;
        public AuditWriter(JdbcTemplate jdbc) { this.jdbc = jdbc; }

        @Transactional(propagation = Propagation.REQUIRES_NEW)
        public Attempt persist(Published event) { return insert(jdbc, event, "NEW"); }
    }

    public static class Listener {
        private final JdbcTemplate jdbc;
        private final AuditWriter writer;
        final List<Attempt> attempts = new ArrayList<>();
        public Listener(JdbcTemplate jdbc, AuditWriter writer) {
            this.jdbc = jdbc;
            this.writer = writer;
        }

        @TransactionalEventListener(phase = TransactionPhase.AFTER_COMMIT)
        public void afterPublish(Published event) {
            attempts.add(event.useNewTx() ? writer.persist(event) : insert(jdbc, event, "BOUND"));
        }
    }

    @Configuration(proxyBeanMethods = false)
    @EnableTransactionManagement(proxyTargetClass = true)
    public static class Components {
        @Bean public DataSource dataSource() {
            var ds = new DriverManagerDataSource() {
                @Override protected Connection getConnectionFromDriver(Properties props) throws SQLException {
                    Connection connection = super.getConnectionFromDriver(props);
                    try {
                        connection.setAutoCommit(false);
                        return connection;
                    } catch (SQLException e) {
                        try { connection.close(); } catch (SQLException close) { e.addSuppressed(close); }
                        throw e;
                    }
                }
            };
            ds.setUrl("jdbc:mysql://127.0.0.1:" + System.getenv("LAB_JDBC_PORT") + "/box_tx_lab"
                + "?sslMode=VERIFY_CA&fallbackToSystemTrustStore=false&connectTimeout=3000&socketTimeout=5000");
            ds.setUsername("root");
            ds.setPassword(System.getenv("LAB_JDBC_PASSWORD"));
            var p = new Properties();
            p.setProperty("trustCertificateKeyStoreUrl", System.getenv("LAB_JDBC_TRUST"));
            p.setProperty("trustCertificateKeyStoreType", "PKCS12");
            p.setProperty("trustCertificateKeyStorePassword", System.getenv("LAB_JDBC_TRUST_PASSWORD"));
            ds.setConnectionProperties(p);
            return ds;
        }
        @Bean public JdbcTemplate jdbc(DataSource ds) { return new JdbcTemplate(ds); }
        @Bean public PlatformTransactionManager transactionManager(DataSource ds) {
            return new DataSourceTransactionManager(ds);
        }
        @Bean public AuditWriter writer(JdbcTemplate jdbc) { return new AuditWriter(jdbc); }
        @Bean public Listener listener(JdbcTemplate jdbc, AuditWriter writer) { return new Listener(jdbc, writer); }
    }

    static void require(boolean ok, String detail) { if (!ok) throw new AssertionError(detail); }
    static long conn(JdbcTemplate jdbc) { return jdbc.queryForObject("SELECT CONNECTION_ID()", Long.class); }
    static int count(JdbcTemplate jdbc, int boxId) {
        return jdbc.queryForObject("SELECT COUNT(*) FROM publication_audit WHERE box_id=?", Integer.class, boxId);
    }
    static Attempt insert(JdbcTemplate jdbc, Published e, String mode) {
        long c = conn(jdbc);
        int rev = jdbc.queryForObject("SELECT revision FROM box_config WHERE id=?", Integer.class, e.boxId());
        require(rev == e.revision(), "audit must see the committed box revision");
        int touched = jdbc.update(
            "INSERT INTO publication_audit (box_id,revision) VALUES (?,?) ON DUPLICATE KEY UPDATE box_id=box_id",
            e.boxId(), e.revision());
        return new Attempt(e.boxId(), mode, c, touched);
    }

    public static void main(String[] args) {
        try (var app = new AnnotationConfigApplicationContext(Components.class)) {
            var jdbc = app.getBean(JdbcTemplate.class);
            var listener = app.getBean(Listener.class);
            var outer = new TransactionTemplate(app.getBean(PlatformTransactionManager.class));
            require(AopUtils.isAopProxy(app.getBean(AuditWriter.class)), "separate transactional bean required");
            require(jdbc.queryForObject("SELECT @@autocommit", Integer.class) == 0, "fixture requires autocommit=false");
            require(!jdbc.queryForObject("SHOW SESSION STATUS LIKE 'Ssl_cipher'", (r,n) -> r.getString(2)).isEmpty(),
                    "expected MySQL TLS");
            long wrongConn = outer.execute(status -> {
                long c = conn(jdbc);
                require(jdbc.update("UPDATE box_config SET revision=2 WHERE id=1") == 1, "update box 1");
                app.publishEvent(new Published(1, 2, false, c));
                require(listener.attempts.isEmpty(), "listener ran before commit");
                return c;
            });
            require(listener.attempts.equals(List.of(new Attempt(1, "BOUND", wrongConn, 1))),
                    "after-commit direct insert executed using the still-bound connection");
            require(count(jdbc, 1) == 0, "direct after-commit write was not durably committed");

            long rightConn = outer.execute(status -> {
                long c = conn(jdbc);
                require(jdbc.update("UPDATE box_config SET revision=2 WHERE id=2") == 1, "update box 2");
                app.publishEvent(new Published(2, 2, true, c));
                require(listener.attempts.size() == 1, "listener ran before commit");
                return c;
            });
            var good = listener.attempts.get(1);
            require(good.boxId() == 2 && good.connection() != rightConn && good.touched() == 1 && count(jdbc, 2) == 1,
                    "REQUIRES_NEW must commit one audit on a distinct connection");
            outer.executeWithoutResult(status -> app.publishEvent(new Published(2, 2, true, conn(jdbc))));
            require(listener.attempts.size() == 3 && count(jdbc, 2) == 1,
                    "same box revision must not create an extra audit");

            outer.executeWithoutResult(status -> {
                require(jdbc.update("UPDATE box_config SET revision=2 WHERE id=3") == 1, "update box 3");
                app.publishEvent(new Published(3, 2, true, conn(jdbc)));
                status.setRollbackOnly();
            });
            app.publishEvent(new Published(2, 2, true, -1));
            require(listener.attempts.size() == 3 && count(jdbc, 3) == 0,
                    "rollback and non-transactional publication must not invoke this listener");
            System.out.println("after commit on bound connection: INSERT=1 but zero durable audit rows; box already v2");
            System.out.println("after commit via proxy REQUIRES_NEW: different connection, one audit; replay no duplicate");
            System.out.println("rollback/no-transaction events not dispatched to this listener");
        }
    }
}
