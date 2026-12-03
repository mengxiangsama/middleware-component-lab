package io.github.middlewarelab.jobrunr;

import java.time.Duration;
import java.util.UUID;
import org.h2.jdbcx.JdbcDataSource;
import org.jobrunr.configuration.JobRunr;
import org.jobrunr.jobs.Job;
import org.jobrunr.jobs.states.ProcessingState;
import org.jobrunr.jobs.states.StateName;
import org.jobrunr.jobs.states.SucceededState;
import org.jobrunr.server.JobActivator;
import org.jobrunr.storage.StorageProvider;
import org.jobrunr.storage.sql.common.SqlStorageProviderFactory;

import static org.jobrunr.server.BackgroundJobServerConfiguration.usingStandardBackgroundJobServerConfiguration;

public class ShipmentJobProcess {
    public static void main(String[] args) throws Exception {
        if (args.length != 3) {
            throw new IllegalArgumentException("expected mode, private H2 JDBC URL and job UUID");
        }
        String mode = args[0];
        var source = new JdbcDataSource();
        source.setURL(args[1]);
        source.setUser("sa");
        UUID jobId = UUID.fromString(args[2]);
        try {
            switch (mode) {
                case "enqueue" -> enqueue(source, jobId);
                case "work" -> work(source, jobId);
                default -> throw new IllegalArgumentException("unknown purpose: " + mode);
            }
        } finally {
            JobRunr.destroy();
        }
    }

    private static void enqueue(JdbcDataSource source, UUID jobId) throws Exception {
        try (var connection = source.getConnection(); var schema = connection.createStatement()) {
            schema.executeUpdate("""
                    CREATE TABLE shipment_pick_list (
                        shipment_id VARCHAR(40) PRIMARY KEY,
                        warehouse VARCHAR(20) NOT NULL,
                        state VARCHAR(30) NOT NULL
                    )
                    """);
        }
        var storage = SqlStorageProviderFactory.using(source);
        var scheduler = JobRunr.configure().useStorageProvider(storage).initialize().getJobScheduler();
        var enqueued = scheduler.<PrepareShipment>enqueue(jobId, job -> job.createPickList("SHIP-1042", "east"));
        require(jobId.equals(enqueued.asUUID()), "unexpected job ID");
        require(storage.getJobById(jobId).getState() == StateName.ENQUEUED, "producer job was not stored as enqueued");
        System.out.println("Producer stored ENQUEUED " + jobId + " with no BackgroundJobServer.");
    }

    private static void work(JdbcDataSource source, UUID jobId) throws Exception {
        var storage = SqlStorageProviderFactory.using(source);
        var service = new PrepareShipment(source);
        JobRunr.configure()
                .useStorageProvider(storage)
                .useJobActivator(new JobActivator() {
                    @Override
                    public <T> T activateJob(Class<T> type) {
                        require(type == PrepareShipment.class, "unexpected background service: " + type);
                        return type.cast(service);
                    }
                })
                .useBackgroundJobServer(usingStandardBackgroundJobServerConfiguration()
                        .andName("shipment-lab-worker").andWorkerCount(1).andPollIntervalInSeconds(5), false)
                .initialize();
        var server = JobRunr.getBackgroundJobServer();
        require(!server.isRunning(), "worker should wait while observing the stored job");
        require(storage.getJobById(jobId).getState() == StateName.ENQUEUED, "new JVM could not recover the enqueued job");
        System.out.println("Worker found persisted ENQUEUED " + jobId + " before starting its processor.");

        server.start();
        Job done = awaitSucceeded(storage, jobId);
        require(done.getJobStatesOfType(ProcessingState.class).count() == 1, "expected one processing attempt");
        require(done.getJobStatesOfType(SucceededState.class).count() == 1, "expected one success state");
        System.out.println("Worker completed SUCCEEDED " + jobId + " with one processing attempt.");
    }

    private static Job awaitSucceeded(StorageProvider storage, UUID jobId) throws InterruptedException {
        long deadline = System.nanoTime() + Duration.ofSeconds(18).toNanos();
        Job last;
        do {
            last = storage.getJobById(jobId);
            if (last.getState() == StateName.SUCCEEDED) {
                return last;
            }
            require(last.getState() == StateName.ENQUEUED || last.getState() == StateName.PROCESSING,
                    "job entered an unexpected state: " + last.getJobStates());
            Thread.sleep(100);
        } while (System.nanoTime() < deadline);
        throw new IllegalStateException("job never completed: " + last.getJobStates());
    }

    private static void require(boolean condition, String message) {
        if (!condition) {
            throw new IllegalStateException(message);
        }
    }
}
