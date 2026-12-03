package io.github.middlewarelab.envers;

import java.util.List;
import java.util.UUID;

import org.hibernate.Session;
import org.hibernate.SessionFactory;
import org.hibernate.Transaction;
import org.hibernate.cfg.AvailableSettings;
import org.hibernate.cfg.Configuration;
import org.hibernate.envers.AuditReaderFactory;
import org.junit.jupiter.api.Test;

import static org.junit.jupiter.api.Assertions.assertEquals;

class WarehouseStockHistoryTest {
    private static final String SKU = "sku-101";

    @Test
    void historyContainsCommittedQuantitiesOnly() {
        try (SessionFactory warehouse = warehouse()) {
            warehouse.inTransaction(session -> session.persist(new WarehouseStock(SKU, 5)));
            warehouse.inTransaction(session -> session.find(WarehouseStock.class, SKU).replaceAvailableUnits(9));

            try (Session session = warehouse.openSession()) {
                Transaction transaction = session.beginTransaction();
                try {
                    session.find(WarehouseStock.class, SKU).replaceAvailableUnits(13);
                    session.flush();
                    Integer flushed = session.createNativeQuery("""
                            SELECT available_units FROM warehouse_stock WHERE sku = :sku
                            """, Integer.class)
                            .setParameter("sku", SKU)
                            .getSingleResult();
                    assertEquals(13, flushed);
                } finally {
                    transaction.rollback();
                }
            }

            try (Session session = warehouse.openSession()) {
                assertEquals(9, session.find(WarehouseStock.class, SKU).availableUnits());

                var audit = AuditReaderFactory.get(session);
                List<Number> revisions = audit.getRevisions(WarehouseStock.class, SKU);
                List<Integer> committedQuantities = revisions.stream()
                        .map(revision -> audit.find(WarehouseStock.class, SKU, revision).availableUnits())
                        .toList();

                assertEquals(List.of(5, 9), committedQuantities);
            }
        }
    }

    private static SessionFactory warehouse() {
        return new Configuration()
                .addAnnotatedClass(WarehouseStock.class)
                .setProperty(AvailableSettings.JAKARTA_JDBC_URL, "jdbc:h2:mem:envers_" + UUID.randomUUID())
                .setProperty(AvailableSettings.JAKARTA_JDBC_USER, "sa")
                .setProperty(AvailableSettings.HBM2DDL_AUTO, "create-drop")
                .buildSessionFactory();
    }
}
