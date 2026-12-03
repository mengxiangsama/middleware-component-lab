package io.github.middlewarelab.warehousepartitions;

import org.springframework.batch.core.configuration.annotation.EnableBatchProcessing;
import org.springframework.batch.core.configuration.annotation.EnableJdbcJobRepository;
import org.springframework.batch.core.job.Job;
import org.springframework.batch.core.job.builder.JobBuilder;
import org.springframework.batch.core.partition.Partitioner;
import org.springframework.batch.core.repository.JobRepository;
import org.springframework.batch.core.step.Step;
import org.springframework.batch.core.step.builder.StepBuilder;
import org.springframework.batch.infrastructure.item.ExecutionContext;
import org.springframework.batch.infrastructure.repeat.RepeatStatus;
import org.springframework.beans.factory.annotation.Qualifier;
import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Configuration;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.jdbc.datasource.embedded.EmbeddedDatabase;
import org.springframework.jdbc.datasource.embedded.EmbeddedDatabaseBuilder;
import org.springframework.jdbc.datasource.embedded.EmbeddedDatabaseType;
import org.springframework.jdbc.support.JdbcTransactionManager;
import org.springframework.scheduling.concurrent.ThreadPoolTaskExecutor;

import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.concurrent.ConcurrentHashMap;
import java.util.concurrent.CyclicBarrier;

import static java.util.concurrent.TimeUnit.SECONDS;

@Configuration(proxyBeanMethods = false)
@EnableBatchProcessing
@EnableJdbcJobRepository
class WarehouseJobConfig {
    static final String WAREHOUSE_KEY = "warehouse";
    private static final List<String> WAREHOUSES = List.of("east", "north", "west");

    @Bean(destroyMethod = "shutdown")
    EmbeddedDatabase dataSource() {
        return new EmbeddedDatabaseBuilder().generateUniqueName(true).setType(EmbeddedDatabaseType.H2)
                .addScript("classpath:org/springframework/batch/core/schema-h2.sql")
                .build();
    }

    @Bean
    JdbcTransactionManager transactionManager(EmbeddedDatabase dataSource) {
        return new JdbcTransactionManager(dataSource);
    }

    @Bean
    JdbcTemplate jdbc(EmbeddedDatabase dataSource) {
        return new JdbcTemplate(dataSource);
    }

    @Bean
    ThreadPoolTaskExecutor warehouseExecutor() {
        var executor = new ThreadPoolTaskExecutor();
        executor.setCorePoolSize(WAREHOUSES.size());
        executor.setMaxPoolSize(WAREHOUSES.size());
        executor.setThreadNamePrefix("warehouse-worker-");
        executor.setWaitForTasksToCompleteOnShutdown(true);
        executor.setAwaitTerminationSeconds(5);
        return executor;
    }

    @Bean
    Partitioner warehousePartitions() {
        return gridSize -> {
            var contexts = new LinkedHashMap<String, ExecutionContext>();
            for (String warehouse : WAREHOUSES) {
                contexts.put(warehouse, new ExecutionContext(Map.of(WAREHOUSE_KEY, warehouse)));
            }
            return contexts;
        };
    }

    @Bean
    WorkerProbe workerProbe() {
        return new WorkerProbe();
    }

    @Bean
    Step warehouseWorker(JobRepository repository, JdbcTransactionManager transactionManager,
                         JdbcTemplate jdbc, WorkerProbe probe) {
        return new StepBuilder("warehouseWorker", repository).tasklet((contribution, chunk) -> {
            var warehouse = contribution.getStepExecution().getExecutionContext().getString(WAREHOUSE_KEY);
            probe.arrive(warehouse);

            int rows = jdbc.update("""
                    INSERT INTO warehouse_summary (warehouse, shipment_count, fee_cents)
                    SELECT ?, COUNT(*), COALESCE(SUM(fee_cents), 0)
                    FROM daily_shipment WHERE warehouse = ?
                    """, warehouse, warehouse);
            contribution.incrementWriteCount(rows);
            return RepeatStatus.FINISHED;
        }, transactionManager).build();
    }

    @Bean
    Step warehouseManager(JobRepository repository, @Qualifier("warehouseWorker") Step worker,
                          Partitioner warehousePartitions, ThreadPoolTaskExecutor warehouseExecutor) {
        return new StepBuilder("warehouseManager", repository)
                .partitioner(worker.getName(), warehousePartitions)
                .step(worker)
                .gridSize(WAREHOUSES.size())
                .taskExecutor(warehouseExecutor)
                .build();
    }

    @Bean
    Job warehouseSummary(JobRepository repository, @Qualifier("warehouseManager") Step manager) {
        return new JobBuilder("warehouseSummary", repository).start(manager).build();
    }

    static class WorkerProbe {
        private final CyclicBarrier ready = new CyclicBarrier(WAREHOUSES.size());
        private final Map<String, String> threads = new ConcurrentHashMap<>();

        void arrive(String warehouse) throws Exception {
            if (threads.putIfAbsent(warehouse, Thread.currentThread().getName()) != null) {
                throw new IllegalStateException("Repeated worker for warehouse " + warehouse);
            }
            ready.await(6, SECONDS);
        }

        Map<String, String> threads() {
            return Map.copyOf(threads);
        }
    }
}
