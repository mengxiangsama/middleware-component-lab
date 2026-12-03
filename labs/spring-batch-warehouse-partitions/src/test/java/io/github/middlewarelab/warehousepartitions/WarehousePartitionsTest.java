package io.github.middlewarelab.warehousepartitions;

import io.github.middlewarelab.warehousepartitions.WarehouseJobConfig.WorkerProbe;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.Timeout;
import org.springframework.batch.core.BatchStatus;
import org.springframework.batch.core.job.Job;
import org.springframework.batch.core.job.parameters.JobParametersBuilder;
import org.springframework.batch.core.launch.JobOperator;
import org.springframework.batch.core.repository.JobRepository;
import org.springframework.context.annotation.AnnotationConfigApplicationContext;
import org.springframework.jdbc.core.JdbcTemplate;

import java.util.HashSet;
import java.util.List;
import java.util.Map;
import java.util.Set;
import java.util.TreeMap;

import static io.github.middlewarelab.warehousepartitions.WarehouseJobConfig.WAREHOUSE_KEY;
import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertNotNull;
import static org.junit.jupiter.api.Assertions.assertTrue;

@Timeout(25)
class WarehousePartitionsTest {
    @Test
    void summarizesOnlyEachWarehouseAndReloadsItsWorkerMetadataFromH2() throws Exception {
        try (var context = new AnnotationConfigApplicationContext(WarehouseJobConfig.class)) {
            var jdbc = context.getBean(JdbcTemplate.class);
            seed(jdbc);
            var operator = context.getBean(JobOperator.class);
            var parameters = new JobParametersBuilder().addString("summaryRun", "demo-day").toJobParameters();
            var execution = operator.start(context.getBean(Job.class), parameters);

            assertEquals(BatchStatus.COMPLETED, execution.getStatus(),
                    () -> execution.getAllFailureExceptions().toString());
            var summaries = jdbc.query("""
                    SELECT warehouse, shipment_count, fee_cents FROM warehouse_summary ORDER BY warehouse
                    """, (row, index) -> new Summary(row.getString(1), row.getLong(2), row.getLong(3)));
            assertEquals(List.of(new Summary("east", 2, 1500), new Summary("north", 0, 0),
                    new Summary("west", 1, 2000)), summaries);

            var steps = jdbc.queryForList("""
                    SELECT STEP_NAME FROM BATCH_STEP_EXECUTION
                    WHERE JOB_EXECUTION_ID = ? AND STATUS = 'COMPLETED' ORDER BY STEP_NAME
                    """, String.class, execution.getId());
            assertEquals(List.of("warehouseManager", "warehouseWorker:east", "warehouseWorker:north",
                    "warehouseWorker:west"), steps);

            var repository = context.getBean(JobRepository.class);
            var scopes = new TreeMap<String, String>();
            for (var step : execution.getStepExecutions()) {
                if (step.getStepName().startsWith("warehouseWorker:")) {
                    var saved = repository.getStepExecution(step.getId());
                    assertNotNull(saved);
                    assertEquals(1L, saved.getWriteCount());
                    scopes.put(saved.getStepName(), saved.getExecutionContext().getString(WAREHOUSE_KEY));
                }
            }
            assertEquals(Map.of("warehouseWorker:east", "east", "warehouseWorker:north", "north",
                    "warehouseWorker:west", "west"), scopes);

            var threadNames = context.getBean(WorkerProbe.class).threads();
            assertEquals(Set.of("east", "north", "west"), threadNames.keySet());
            assertEquals(3, new HashSet<>(threadNames.values()).size());
            assertTrue(threadNames.values().stream().allMatch(name -> name.startsWith("warehouse-worker-")));
            System.out.printf("Warehouse summaries=%s; persisted worker contexts=%s; distinct worker threads=3%n",
                    summaries, scopes);
        }
    }

    private static void seed(JdbcTemplate jdbc) {
        jdbc.execute("CREATE TABLE daily_shipment (id INT PRIMARY KEY, warehouse VARCHAR(20), fee_cents BIGINT)");
        jdbc.execute("""
                CREATE TABLE warehouse_summary (
                    warehouse VARCHAR(20) PRIMARY KEY, shipment_count BIGINT, fee_cents BIGINT
                )
                """);
        jdbc.update("INSERT INTO daily_shipment VALUES (1, 'east', 1200), (2, 'east', 300), (3, 'west', 2000)");
    }

    private record Summary(String warehouse, long shipments, long feeCents) {
    }
}
