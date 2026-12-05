import java.sql.*;
import java.util.List;
import org.jooq.DSLContext;
import org.jooq.SQLDialect;
import org.jooq.exception.DataAccessException;
import org.jooq.impl.DSL;

class Verify {
    static final String URL="jdbc:h2:mem:shipments";
    static void save(DSLContext d,String shipment,String sku,int qty) {
        d.execute("INSERT INTO line(shipment, sku, qty) VALUES (?,?,?)",shipment,sku,qty);
    }
    static List<String> selected(DSLContext d) {
        return d.fetch("SELECT shipment FROM line ORDER BY shipment").getValues(0,String.class);
    }
    static void equals(Object got,Object expected) {
        if(!got.equals(expected)) throw new AssertionError("got "+got+" but wanted "+expected);
    }
    static void expectDuplicate(DataAccessException e) {
        equals(e.sqlState(),"23505");
    }
    public static void main(String[] args) throws Exception {
        try(var writer=DriverManager.getConnection(URL,"sa","");
            var reader=DriverManager.getConnection(URL,"sa","")) {
            var d=DSL.using(writer,SQLDialect.H2);
            var observer=DSL.using(reader,SQLDialect.H2);
            d.execute("CREATE TABLE line(shipment VARCHAR PRIMARY KEY, sku VARCHAR NOT NULL, qty INT NOT NULL CHECK(qty>0))");
            d.transaction(cfg -> {
                var outer=DSL.using(cfg);
                save(outer,"good-1","SKU-A",2);
                try {
                    outer.transaction(nested -> {
                        var step=DSL.using(nested);
                        save(step,"bad-staged","SKU-B",1);
                        save(step,"good-1","SKU-B",3);
                    });
                    throw new AssertionError("duplicate was not rejected");
                } catch (DataAccessException e) {
                    expectDuplicate(e);
                }
                equals(selected(outer),List.of("good-1"));
                equals(selected(observer),List.of());
                save(outer,"good-2","SKU-A",5);
            });
            equals(selected(observer),List.of("good-1","good-2"));
            try {
                d.transaction(cfg -> {
                    var outer=DSL.using(cfg);
                    save(outer,"new-uncommitted","SKU-C",1);
                    outer.transaction(nested -> save(DSL.using(nested),"good-2","SKU-C",1));
                });
                throw new AssertionError("failure escaped neither savepoint nor outer transaction");
            } catch (DataAccessException e) {
                expectDuplicate(e);
            }
            equals(selected(observer),List.of("good-1","good-2"));
            System.out.println("caught outside nested transaction: two valid committed; staged invalid row gone");
            System.out.println("uncaught within outer transaction: all new rows gone");
        }
    }
}
