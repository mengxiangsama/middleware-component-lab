import javax.sql.DataSource;
import org.springframework.aop.support.AopUtils;
import org.springframework.context.annotation.AnnotationConfigApplicationContext;
import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Configuration;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.jdbc.datasource.DataSourceTransactionManager;
import org.springframework.jdbc.datasource.DriverManagerDataSource;
import org.springframework.transaction.PlatformTransactionManager;
import org.springframework.transaction.TransactionDefinition;
import org.springframework.transaction.annotation.EnableTransactionManagement;
import org.springframework.transaction.annotation.Isolation;
import org.springframework.transaction.annotation.Propagation;
import org.springframework.transaction.annotation.Transactional;
import org.springframework.transaction.support.TransactionTemplate;

public class Verify {
    private static final int BOX = 1;

    public record Read(int revision, long connection) {}
    public record SelfCall(Read read, long writeConnection) {}
    static final class PublishFailed extends RuntimeException {}

    public interface GiftService {
        @Transactional(propagation=Propagation.REQUIRES_NEW, readOnly=true,
                       isolation=Isolation.READ_COMMITTED)
        Read readCommitted();

        @Transactional(propagation=Propagation.REQUIRES_NEW)
        long saveIndependently(String gift);

        @Transactional(propagation=Propagation.REQUIRED)
        Read readWithPublisher();

        @Transactional(propagation=Propagation.REQUIRED)
        long saveWithPublisher(String gift);

        SelfCall callThroughThis(String gift);
    }

    // Deliberately no transaction annotations on implementations.
    public static class GiftServiceImpl implements GiftService {
        private final JdbcTemplate jdbc;
        public GiftServiceImpl(JdbcTemplate jdbc) { this.jdbc=jdbc; }

        @Override public Read readCommitted() { return view(jdbc); }
        @Override public long saveIndependently(String gift) { return save(jdbc,gift); }
        @Override public Read readWithPublisher() { return view(jdbc); }
        @Override public long saveWithPublisher(String gift) { return save(jdbc,gift); }
        @Override public SelfCall callThroughThis(String gift) {
            return new SelfCall(this.readCommitted(),this.saveIndependently(gift));
        }
    }

    @Configuration(proxyBeanMethods=false)
    @EnableTransactionManagement(proxyTargetClass=false)
    public static class JdkProxy {}

    @Configuration(proxyBeanMethods=false)
    @EnableTransactionManagement(proxyTargetClass=true)
    public static class ClassProxy {}

    @Configuration(proxyBeanMethods=false)
    public static class Components {
        @Bean public DataSource dataSource() {
            var ds = new DriverManagerDataSource();
            ds.setUrl("jdbc:mysql://127.0.0.1:" + System.getenv("LAB_JDBC_PORT") + "/box_tx_lab"
                + "?sslMode=VERIFY_CA&fallbackToSystemTrustStore=false&connectTimeout=3000&socketTimeout=5000");
            ds.setUsername("root");
            ds.setPassword(System.getenv("LAB_JDBC_PASSWORD"));
            var p = new java.util.Properties();
            p.setProperty("trustCertificateKeyStoreUrl",System.getenv("LAB_JDBC_TRUST"));
            p.setProperty("trustCertificateKeyStoreType","PKCS12");
            p.setProperty("trustCertificateKeyStorePassword",System.getenv("LAB_JDBC_TRUST_PASSWORD"));
            ds.setConnectionProperties(p);
            return ds;
        }
        @Bean public JdbcTemplate jdbc(DataSource ds) { return new JdbcTemplate(ds); }
        @Bean public PlatformTransactionManager transactionManager(DataSource ds) {
            return new DataSourceTransactionManager(ds);
        }
        @Bean public GiftService giftService(JdbcTemplate jdbc) { return new GiftServiceImpl(jdbc); }
    }

    static void require(boolean ok,String detail) { if (!ok) throw new AssertionError(detail); }
    static long connection(JdbcTemplate jdbc) { return jdbc.queryForObject("SELECT CONNECTION_ID()",Long.class); }
    static Read view(JdbcTemplate jdbc) {
        return jdbc.queryForObject("SELECT revision, CONNECTION_ID() FROM box_config WHERE id=?",
            (r,n)->new Read(r.getInt(1),r.getLong(2)),BOX);
    }
    static long save(JdbcTemplate jdbc,String gift) {
        long id=connection(jdbc);
        // No FK or other lock dependency on the uncommitted box row.
        require(jdbc.update("INSERT INTO gift_link VALUES (?,?)",gift,BOX)==1,"insert one gift");
        return id;
    }
    static int count(JdbcTemplate jdbc,String gift) {
        return jdbc.queryForObject("SELECT COUNT(*) FROM gift_link WHERE gift=?",Integer.class,gift);
    }

    static void exercise(Class<?> proxyMode, boolean classProxy,String prefix) {
        try (var app = new AnnotationConfigApplicationContext(Components.class,proxyMode)) {
            var jdbc=app.getBean(JdbcTemplate.class);
            var gift=app.getBean(GiftService.class);
            require(classProxy ? AopUtils.isCglibProxy(gift) : AopUtils.isJdkDynamicProxy(gift),
                    "unexpected proxy type");
            require(!jdbc.queryForObject("SHOW SESSION STATUS LIKE 'Ssl_cipher'",(r,n)->r.getString(2)).isEmpty(),
                    "expected MySQL connection TLS");
            var outer=new TransactionTemplate(app.getBean(PlatformTransactionManager.class));
            outer.setIsolationLevel(TransactionDefinition.ISOLATION_READ_COMMITTED);
            try {
                outer.executeWithoutResult(status->{
                    long publisher=connection(jdbc);
                    require(jdbc.update("UPDATE box_config SET revision=2 WHERE id=?",BOX)==1, "outer edit");
                    var joined=gift.readWithPublisher();
                    var independent=gift.readCommitted();
                    require(joined.equals(new Read(2,publisher)),"REQUIRED must see its own uncommitted write");
                    require(independent.revision()==1 && independent.connection()!=publisher,
                            "REQUIRES_NEW must see previously committed config on another connection");
                    require(gift.saveIndependently(prefix+"-new")!=publisher,
                            "independent write must use a new connection");
                    require(gift.saveWithPublisher(prefix+"-joined")==publisher,"REQUIRED must join");
                    var direct=gift.callThroughThis(prefix+"-self");
                    require(direct.equals(new SelfCall(new Read(2,publisher),publisher)),
                            "this.* goes straight to the target, bypassing its advice");
                    require(connection(jdbc)==publisher,"caller connection must be resumed");
                    throw new PublishFailed();
                });
                throw new AssertionError("outer publish must fail");
            } catch (PublishFailed expected) {
                // Fresh autocommit connections after the outer transaction has ended.
                require(view(jdbc).revision()==1,"outer edit must roll back");
                require(count(jdbc,prefix+"-new")==1,"independent gift must remain");
                require(count(jdbc,prefix+"-joined")==0 && count(jdbc,prefix+"-self")==0,
                        "joined and self-called writes must roll back");
            }
            System.out.println(prefix + " proxy: caller/REQUIRED/self see revision 2 on same connection; "
                + "REQUIRES_NEW sees 1 on another; only independently committed link survives");
        }
    }

    public static void main(String[] ignored) {
        exercise(JdkProxy.class,false,"JDK");
        exercise(ClassProxy.class,true,"class");
    }
}
