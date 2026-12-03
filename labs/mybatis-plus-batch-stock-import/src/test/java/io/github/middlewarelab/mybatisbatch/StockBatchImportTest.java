package io.github.middlewarelab.mybatisbatch;

import java.sql.Connection;
import java.sql.SQLException;
import java.sql.Statement;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.List;
import javax.sql.DataSource;
import org.apache.ibatis.exceptions.PersistenceException;
import org.apache.ibatis.executor.BatchExecutorException;
import org.apache.ibatis.executor.BatchResult;
import org.junit.jupiter.api.Test;
import org.mybatis.spring.annotation.MapperScan;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.SpringBootConfiguration;
import org.springframework.boot.autoconfigure.EnableAutoConfiguration;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.context.annotation.Import;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.transaction.PlatformTransactionManager;
import org.springframework.transaction.support.TransactionTemplate;

import static org.junit.jupiter.api.Assertions.assertArrayEquals;
import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertInstanceOf;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;

@SpringBootTest(classes = StockBatchImportTest.BatchTestApplication.class)
class StockBatchImportTest {
    @Autowired
    private StockBatchImporter importer;

    @Autowired
    private DataSource dataSource;

    @Autowired
    private JdbcTemplate jdbc;

    @Autowired
    private PlatformTransactionManager transactionManager;

    @Test
    void commitsFlushedRowsOrRollsBackTheEntireImportOnDuplicateSku() {
        List<StockRow> baseline = List.of(
                new StockRow(101L, "TRIPOD", 7), new StockRow(102L, "LAMP", 14), new StockRow(103L, "BAG", 22));
        assertTrue(readCommitted().isEmpty());
        new TransactionTemplate(transactionManager).executeWithoutResult(status -> {
            List<BatchResult> flushes = importer.importRows(baseline);
            assertEquals(2, flushes.size());
            assertArrayEquals(new int[]{1, 1}, flushes.get(0).getUpdateCounts());
            assertArrayEquals(new int[]{1}, flushes.get(1).getUpdateCounts());
            assertEquals(3, jdbc.queryForObject("SELECT COUNT(*) FROM warehouse_stock", Integer.class));
            assertTrue(readCommitted().isEmpty(), "independent connection must see no uncommitted rows");
            System.out.println("Successful import flushed [1, 1] and [1]; transaction sees 3 rows, separate connection sees 0.");
        });
        assertEquals(baseline, readCommitted());
        System.out.println("After commit, independent JDBC reader sees all initial 3 rows.");

        List<StockRow> badImport = List.of(
                new StockRow(201L, "CABLE", 1), new StockRow(202L, "CHARGER", 2),
                new StockRow(203L, "CASE", 3), new StockRow(204L, "TRIPOD", 400),
                new StockRow(205L, "STAND", 5));
        PersistenceException error = assertThrows(PersistenceException.class, () -> importer.importRows(badImport));
        BatchExecutorException failedFlush = assertInstanceOf(BatchExecutorException.class, error.getCause());
        var jdbcFailure = failedFlush.getBatchUpdateException();
        assertEquals("23505", jdbcFailure.getSQLState());
        assertArrayEquals(new int[]{1, Statement.EXECUTE_FAILED}, jdbcFailure.getUpdateCounts());
        System.out.printf("Duplicate SKU at second flush: SQLState=%s, JDBC update counts=%s.%n",
                jdbcFailure.getSQLState(), Arrays.toString(jdbcFailure.getUpdateCounts()));
        assertEquals(baseline, readCommitted());
        System.out.println("After rollback, independent JDBC reader sees the original 3 rows and no IDs from the failed import.");
    }

    private List<StockRow> readCommitted() {
        // The DataSource hands out a separate connection while Spring binds the writer connection to this thread.
        try (Connection connection = dataSource.getConnection();
             Statement select = connection.createStatement();
             var rows = select.executeQuery("SELECT id, sku, quantity FROM warehouse_stock ORDER BY id")) {
            assertTrue(connection.getAutoCommit());
            assertEquals(Connection.TRANSACTION_READ_COMMITTED, connection.getTransactionIsolation());
            List<StockRow> result = new ArrayList<>();
            while (rows.next()) {
                result.add(new StockRow(rows.getLong("id"), rows.getString("sku"), rows.getInt("quantity")));
            }
            return result;
        } catch (SQLException error) {
            throw new IllegalStateException("independent inventory read failed", error);
        }
    }

    @SpringBootConfiguration(proxyBeanMethods = false)
    @EnableAutoConfiguration
    @MapperScan(basePackageClasses = StockMapper.class)
    @Import(StockBatchImporter.class)
    static class BatchTestApplication { }
}
