import java.nio.file.Files;
import java.nio.file.Path;
import java.sql.SQLException;
import java.util.List;
import java.util.HashMap;
import java.util.Map;
import java.util.Properties;
import org.apache.ibatis.builder.xml.XMLMapperBuilder;
import org.apache.ibatis.datasource.unpooled.UnpooledDataSource;
import org.apache.ibatis.exceptions.PersistenceException;
import org.apache.ibatis.mapping.Environment;
import org.apache.ibatis.session.Configuration;
import org.apache.ibatis.session.SqlSessionFactoryBuilder;
import org.apache.ibatis.transaction.jdbc.JdbcTransactionFactory;

class VerifyMapper {
    static final String NS = "lab.ShipmentExport.";
    static void expect(Object actual,Object expected) {
        if (!expected.equals(actual))
            throw new AssertionError("expected "+expected+", actual "+actual);
    }
    static Map<String,Object> args(int tenant,int type,List<Integer> ids,boolean unknown) {
        var values = new HashMap<String,Object>();
        values.put("tenantId",tenant);
        values.put("deliveryType",type);
        values.put("allowedIds",ids);
        values.put("includeUnknown",unknown);
        return values;
    }
    static Map<String,Object> export(Integer channel, boolean selected,
                                     List<Integer> rows, boolean unknown) {
        var values = args(3,1,List.of(108,201,202,203,204),unknown);
        values.put("channelType",channel);
        values.put("selectedOnly",selected);
        values.put("selectedIds",rows);
        return values;
    }
    static void run(Path xml,boolean serverPrep) throws Exception {
        var jdbc = new Properties();
        jdbc.setProperty("user","root"); // Only for the isolated fixture.
        jdbc.setProperty("password",System.getenv("LAB_JDBC_PASSWORD"));
        jdbc.setProperty("sslMode","VERIFY_CA");
        jdbc.setProperty("trustCertificateKeyStoreUrl",System.getenv("LAB_JDBC_TRUST"));
        jdbc.setProperty("trustCertificateKeyStoreType","PKCS12");
        jdbc.setProperty("trustCertificateKeyStorePassword",System.getenv("LAB_JDBC_TRUST_PASSWORD"));
        jdbc.setProperty("useServerPrepStmts",Boolean.toString(serverPrep));
        jdbc.setProperty("emulateUnsupportedPstmts","false");
        var ds = new UnpooledDataSource("com.mysql.cj.jdbc.Driver",
                  "jdbc:mysql://127.0.0.1:"+System.getenv("LAB_JDBC_PORT")+"/shipment_export",jdbc);
        var config = new Configuration(new Environment("fixture",new JdbcTransactionFactory(),ds));
        try (var in=Files.newInputStream(xml)) {
            new XMLMapperBuilder(in,config,xml.toString(),config.getSqlFragments()).parse();
        }
        var all = List.of(101,102,103,104,105,106,107,108);
        var known = args(1,1,all,false);
        var bound = config.getMappedStatement(NS+"list").getBoundSql(known);
        expect(bound.getParameterMappings().stream().map(m->m.getProperty()).limit(2).toList(),
               List.of("tenantId","deliveryType"));
        expect(bound.getParameterMappings().size(),10);
        expect(config.getMappedStatement(NS+"brokenComment").getBoundSql(known)
               .getParameterMappings().size(),2);
        var selected = config.getMappedStatement(NS+"list")
                             .getBoundSql(export(3,true,List.of(201,202),true));
        expect(selected.getSql().contains("g.channel = ?"),true);
        expect(selected.getParameterMappings().size(),10);
        expect(selected.getParameterMappings().get(7).getProperty(),"channelType");
        try (var s=new SqlSessionFactoryBuilder().build(config).openSession()) {
            expect(s.selectList(NS+"list",known),List.of(101));
            expect(s.selectList(NS+"list",args(1,1,all,true)),List.of(101,103,106));
            expect(s.selectList(NS+"list",args(1,1,List.of(101,103,108),true)),List.of(101,103));
            expect(s.selectList(NS+"list",args(1,1,List.of(105),true)),List.of());
            expect(s.selectList(NS+"list",args(1,1,List.of(),false)),List.of());
            expect(s.selectList(NS+"list",args(1,1,null,false)),List.of());
            expect(s.selectList(NS+"list",args(1,2,all,false)),List.of(107));
            expect(s.selectList(NS+"list",args(2,1,all,false)),List.of(108));
            expect(s.selectList(NS+"list",export(null,false,null,false)),List.of(201,202));
            expect(s.selectList(NS+"list",export(null,false,null,true)),List.of(201,202,204));
            expect(s.selectList(NS+"list",export(3,false,null,true)),List.of(201));
            expect(s.selectList(NS+"list",export(4,false,null,false)),List.of(202));
            expect(s.selectList(NS+"list",export(9,false,null,false)),List.of());
            expect(s.selectList(NS+"list",export(null,true,List.of(202),false)),List.of(202));
            expect(s.selectList(NS+"list",export(3,true,List.of(201,202,204,205,108),true)),
                   List.of(201));
            expect(s.selectList(NS+"list",export(3,true,List.of(202),true)),List.of());
            expect(s.selectList(NS+"list",export(3,true,List.of(205),true)),List.of());
            expect(s.selectList(NS+"list",export(3,true,List.of(108),true)),List.of());
            expect(s.selectList(NS+"list",export(null,true,List.of(),false)),List.of());
            expect(s.selectList(NS+"list",export(null,true,null,false)),List.of());
            System.out.printf("serverPrep=%s: omitted [201,202]; omitted+unknown [201,202,204]; "
                              +"exact 3 [201], 4 [202], blocked 9 []; selected+exact [201]; "
                              +"wrong-channel/unauthorized/cross-tenant/empty/null selections []%n",serverPrep);
            try {
                s.selectList(NS+"brokenComment",known);
                throw new AssertionError("comment marker must not be treated as a real JDBC parameter");
            } catch (PersistenceException ex) {
                Throwable cause = ex;
                while (cause != null && !(cause instanceof SQLException)) cause=cause.getCause();
                if (!(cause instanceof SQLException sql) ||
                        !sql.getMessage().contains(serverPrep ? "Parameter index out of bounds" :
                                                   "Parameter index out of range"))
                    throw ex;
                System.out.printf("serverPrep=%s: SQLState %s, %s%n",
                                  serverPrep,sql.getSQLState(),sql.getMessage());
            }
        }
        System.out.printf("serverPrep=%s: known [101]; allowed unknown [101,103,106]; scoped [101,103]; "
                          +"blocked/empty/null scope []; other type [107]; tenant 2 [108]%n",serverPrep);
    }
    public static void main(String[] args) throws Exception {
        run(Path.of(args[0]),false);
        run(Path.of(args[0]),true);
    }
}
