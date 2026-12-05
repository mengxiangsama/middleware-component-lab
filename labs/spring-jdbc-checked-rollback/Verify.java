import java.util.List;
import javax.sql.DataSource;
import org.h2.jdbcx.JdbcDataSource;
import org.springframework.aop.support.AopUtils;
import org.springframework.context.annotation.*;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.jdbc.datasource.DataSourceTransactionManager;
import org.springframework.transaction.annotation.*;

public class Verify {
    static final String URL="jdbc:h2:mem:checked;DB_CLOSE_DELAY=-1";
    public static final class MissingCarrier extends Exception {}
    public interface Dispatch {
        void ordinary(String id) throws MissingCarrier;
        void rollBackForMissingCarrier(String id) throws MissingCarrier;
        void runtimeFailure(String id);
        void success(String id);
    }
    public static class Store implements Dispatch {
        final JdbcTemplate jdbc;
        Store(JdbcTemplate jdbc){this.jdbc=jdbc;}
        void order(String id){jdbc.update("INSERT INTO shipment(id) VALUES (?)",id);}
        @Transactional public void ordinary(String id) throws MissingCarrier {
            order(id);
            throw new MissingCarrier();
        }
        @Transactional(rollbackFor=MissingCarrier.class)
        public void rollBackForMissingCarrier(String id) throws MissingCarrier {
            order(id);
            throw new MissingCarrier();
        }
        @Transactional public void runtimeFailure(String id) {
            order(id);
            throw new IllegalStateException("carrier unavailable");
        }
        @Transactional public void success(String id) {
            order(id);
            jdbc.update("INSERT INTO dispatch(shipment_id, carrier) VALUES (?,?)",id,"LOCAL");
        }
    }
    static JdbcDataSource source() {
        var s=new JdbcDataSource();
        s.setURL(URL);
        s.setUser("sa");
        return s;
    }
    @Configuration(proxyBeanMethods=false)
    @EnableTransactionManagement
    public static class Wiring {
        @Bean DataSource dataSource(){return source();}
        @Bean DataSourceTransactionManager transactionManager(DataSource ds){return new DataSourceTransactionManager(ds);}
        @Bean Dispatch dispatch(DataSource ds){return new Store(new JdbcTemplate(ds));}
    }
    static void expect(Object got,Object want) {
        if(!java.util.Objects.equals(got,want))throw new AssertionError("expected "+want+", got "+got);
    }
    public static void main(String[] args) {
        var observer=new JdbcTemplate(source());
        observer.execute("CREATE TABLE shipment(id VARCHAR PRIMARY KEY)");
        observer.execute("CREATE TABLE dispatch(shipment_id VARCHAR PRIMARY KEY REFERENCES shipment(id), carrier VARCHAR NOT NULL)");
        try(var ctx=new AnnotationConfigApplicationContext(Wiring.class)) {
            var service=ctx.getBean(Dispatch.class);
            expect(AopUtils.isAopProxy(service),true);
            try {service.ordinary("checked-default");throw new AssertionError("checked exception missing");}
            catch(MissingCarrier expected){}
            try {service.rollBackForMissingCarrier("checked-configured");throw new AssertionError("checked exception missing");}
            catch(MissingCarrier expected){}
            try {service.runtimeFailure("unchecked");throw new AssertionError("unchecked exception missing");}
            catch(IllegalStateException expected){expect(expected.getMessage(),"carrier unavailable");}
            service.success("success");
        }
        expect(observer.queryForList("SELECT id FROM shipment ORDER BY id",String.class),
               List.of("checked-default","success"));
        expect(observer.queryForList("SELECT shipment_id FROM dispatch ORDER BY shipment_id",String.class),
               List.of("success"));
        System.out.println("default checked failure committed a shipment without dispatch");
        System.out.println("explicit rollbackFor and unchecked failure left no rows; success committed both");
    }
}
