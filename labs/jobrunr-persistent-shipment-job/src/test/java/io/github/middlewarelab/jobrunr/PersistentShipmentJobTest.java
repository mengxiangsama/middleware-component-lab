package io.github.middlewarelab.jobrunr;

import java.nio.file.Files;
import java.nio.file.Path;
import java.sql.DriverManager;
import java.sql.SQLException;
import java.util.ArrayList;
import java.util.List;
import java.util.UUID;
import java.util.concurrent.TimeUnit;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.Timeout;
import org.junit.jupiter.api.io.TempDir;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertTrue;

class PersistentShipmentJobTest {
    @TempDir
    Path workspace;

    @Test
    @Timeout(55)
    void processesThePersistedShipmentJobAfterTheProducerJvmExits() throws Exception {
        String database = "jdbc:h2:file:" + workspace.resolve("shipment-jobs");
        UUID jobId = UUID.randomUUID();
        String producer = runProcess("enqueue", database, jobId);
        assertTrue(producer.contains("Producer stored ENQUEUED " + jobId), producer);
        String existingDatabase = database + ";IFEXISTS=TRUE";
        assertTrue(readPickLists(existingDatabase).isEmpty(), "the producer must not write business evidence");
        System.out.println("Producer JVM exited; independent JDBC connection found zero pick-list rows.");

        String worker = runProcess("work", existingDatabase, jobId);
        assertTrue(worker.contains("Worker found persisted ENQUEUED " + jobId), worker);
        assertTrue(worker.contains("Worker completed SUCCEEDED " + jobId + " with one processing attempt."), worker);

        List<PickList> persisted = readPickLists(existingDatabase);
        assertEquals(List.of(new PickList("SHIP-1042", "east", "READY_FOR_PICKING")), persisted);
        System.out.println("Worker JVM exited; independent JDBC connection found one persisted pick list: " + persisted.get(0));
    }

    private String runProcess(String mode, String database, UUID jobId) throws Exception {
        Path java = Path.of(System.getProperty("java.home"), "bin", "java");
        String classpath = System.getProperty("surefire.test.class.path", System.getProperty("java.class.path"));
        Path log = workspace.resolve(mode + ".log");
        Process process = new ProcessBuilder(java.toString(), "-cp", classpath,
                ShipmentJobProcess.class.getName(), mode, database, jobId.toString())
                .redirectErrorStream(true).redirectOutput(log.toFile()).start();
        try {
            assertTrue(process.waitFor(22, TimeUnit.SECONDS), mode + " JVM did not exit: " + Files.readString(log));
            String output = Files.readString(log);
            assertEquals(0, process.exitValue(), output);
            output.lines().filter(line -> line.startsWith("Producer ") || line.startsWith("Worker "))
                    .forEach(System.out::println);
            return output;
        } finally {
            if (process.isAlive()) {
                process.destroyForcibly();
                process.waitFor(3, TimeUnit.SECONDS);
            }
        }
    }

    private static List<PickList> readPickLists(String database) throws SQLException {
        try (var connection = DriverManager.getConnection(database, "sa", "");
             var query = connection.createStatement();
             var rows = query.executeQuery("SELECT shipment_id, warehouse, state FROM shipment_pick_list")) {
            List<PickList> result = new ArrayList<>();
            while (rows.next()) {
                result.add(new PickList(rows.getString(1), rows.getString(2), rows.getString(3)));
            }
            return result;
        }
    }

    private record PickList(String shipmentId, String warehouse, String state) { }
}
