package io.github.middlewarelab.hibernatefetch;

import org.hibernate.Hibernate;
import org.hibernate.SessionFactory;
import org.hibernate.cfg.Configuration;
import org.junit.jupiter.api.Test;

import java.util.List;
import java.util.UUID;

import static org.junit.jupiter.api.Assertions.assertEquals;

class ShipmentFetchTest {
    private static final List<Long> SHIPMENT_IDS = List.of(101L, 102L, 103L);

    @Test
    void loadsTheSameDetailsWithLeftJoinFetchUsingOneJdbcStatement() {
        try (var factory = factory()) {
            seed(factory);

            var stats = factory.getStatistics();
            stats.clear();
            var lazy = loadDetails(factory, """
                    select s from Shipment s
                    where s.id in :ids
                    order by s.id
                    """, false);
            long lazyStatements = stats.getPrepareStatementCount();

            stats.clear();
            var fetched = loadDetails(factory, """
                    select s from Shipment s
                    left join fetch s.parcels
                    where s.id in :ids
                    order by s.id
                    """, true);
            long fetchStatements = stats.getPrepareStatementCount();

            var expected = List.of(new Details(101L, List.of(1001L, 1002L)),
                    new Details(102L, List.of(2001L)), new Details(103L, List.of()));
            assertEquals(expected, lazy);
            assertEquals(expected, fetched);
            assertEquals(4, lazyStatements);
            assertEquals(1, fetchStatements);
            System.out.printf("Lazy JDBC statements=%d; LEFT JOIN FETCH JDBC statements=%d; details=%s%n",
                    lazyStatements, fetchStatements, fetched);
        }
    }

    private static SessionFactory factory() {
        return new Configuration().addAnnotatedClass(Shipment.class).addAnnotatedClass(Parcel.class)
                .setProperty("jakarta.persistence.jdbc.driver", "org.h2.Driver")
                .setProperty("jakarta.persistence.jdbc.url", "jdbc:h2:mem:shipment_fetch_" + UUID.randomUUID())
                .setProperty("jakarta.persistence.jdbc.user", "sa")
                .setProperty("hibernate.hbm2ddl.auto", "create-drop")
                .setProperty("hibernate.generate_statistics", "true")
                .setProperty("hibernate.default_batch_fetch_size", "0")
                .setProperty("hibernate.cache.use_second_level_cache", "false")
                .buildSessionFactory();
    }

    private static void seed(SessionFactory factory) {
        factory.inTransaction(session -> {
            var first = new Shipment(101L);
            first.addParcel(1001L);
            first.addParcel(1002L);
            var second = new Shipment(102L);
            second.addParcel(2001L);

            session.persist(first);
            session.persist(second);
            session.persist(new Shipment(103L));
        });
    }

    private static List<Details> loadDetails(SessionFactory factory, String hql, boolean initialized) {
        return factory.fromTransaction(session -> {
            var shipments = session.createSelectionQuery(hql, Shipment.class)
                    .setParameterList("ids", SHIPMENT_IDS)
                    .getResultList();
            assertEquals(1, factory.getStatistics().getPrepareStatementCount());
            shipments.forEach(shipment -> assertEquals(initialized, Hibernate.isInitialized(shipment.getParcels())));
            return shipments.stream().map(shipment -> new Details(shipment.getId(),
                    shipment.getParcels().stream().map(Parcel::getId).toList())).toList();
        });
    }

    private record Details(long shipmentId, List<Long> parcelIds) {
    }
}
