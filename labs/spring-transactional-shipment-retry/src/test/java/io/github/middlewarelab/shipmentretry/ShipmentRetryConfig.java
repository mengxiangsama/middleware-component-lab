package io.github.middlewarelab.shipmentretry;

import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Configuration;
import org.springframework.dao.TransientDataAccessResourceException;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.jdbc.datasource.embedded.EmbeddedDatabase;
import org.springframework.jdbc.datasource.embedded.EmbeddedDatabaseBuilder;
import org.springframework.jdbc.datasource.embedded.EmbeddedDatabaseType;
import org.springframework.jdbc.support.JdbcTransactionManager;
import org.springframework.resilience.annotation.EnableResilientMethods;
import org.springframework.resilience.annotation.Retryable;
import org.springframework.transaction.annotation.EnableTransactionManagement;
import org.springframework.transaction.annotation.Transactional;
import org.springframework.transaction.support.TransactionSynchronization;
import org.springframework.transaction.support.TransactionSynchronizationManager;

import java.util.ArrayDeque;
import java.util.ArrayList;
import java.util.List;

import static org.junit.jupiter.api.Assertions.assertTrue;

@Configuration(proxyBeanMethods = false)
@EnableResilientMethods
@EnableTransactionManagement
class ShipmentRetryConfig {
    @Bean(destroyMethod = "shutdown")
    EmbeddedDatabase database() {
        return new EmbeddedDatabaseBuilder().setType(EmbeddedDatabaseType.H2)
                .generateUniqueName(true).build();
    }

    @Bean
    JdbcTemplate jdbc(EmbeddedDatabase database) {
        var jdbc = new JdbcTemplate(database);
        jdbc.execute("CREATE TABLE shipment_transition (shipment_id BIGINT PRIMARY KEY, status VARCHAR(20))");
        return jdbc;
    }

    @Bean
    JdbcTransactionManager transactionManager(EmbeddedDatabase database) {
        return new JdbcTransactionManager(database);
    }

    @Bean
    WriteProbe writeProbe() {
        return new WriteProbe();
    }

    @Bean
    ShipmentWriter shipmentWriter(JdbcTemplate jdbc, WriteProbe probe) {
        return new ShipmentWriter(jdbc, probe);
    }

    static class ShipmentWriter {
        private final JdbcTemplate jdbc;
        private final WriteProbe probe;

        ShipmentWriter(JdbcTemplate jdbc, WriteProbe probe) {
            this.jdbc = jdbc;
            this.probe = probe;
        }

        @Retryable(includes = TransientDataAccessResourceException.class, maxRetries = 2, delay = 0)
        @Transactional
        public void markReady(long shipmentId) {
            jdbc.update("INSERT INTO shipment_transition VALUES (?, 'READY')", shipmentId);
            probe.afterInsert();
        }
    }

    static class WriteProbe {
        private final ArrayDeque<RuntimeException> failures = new ArrayDeque<>();
        private final List<Integer> completions = new ArrayList<>();
        private int inserts;

        void failNext(RuntimeException... exceptions) {
            failures.addAll(List.of(exceptions));
        }

        void afterInsert() {
            inserts++;
            assertTrue(TransactionSynchronizationManager.isActualTransactionActive());
            TransactionSynchronizationManager.registerSynchronization(new TransactionSynchronization() {
                @Override
                public void afterCompletion(int status) {
                    completions.add(status);
                }
            });
            var failure = failures.pollFirst();
            if (failure != null) {
                throw failure;
            }
        }

        int inserts() {
            return inserts;
        }

        List<Integer> completions() {
            return List.copyOf(completions);
        }
    }
}
