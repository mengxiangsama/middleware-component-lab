package io.github.middlewarelab.caffeinebulk;

import com.github.benmanes.caffeine.cache.CacheLoader;
import com.github.benmanes.caffeine.cache.Caffeine;
import com.github.benmanes.caffeine.cache.LoadingCache;
import org.h2.jdbcx.JdbcDataSource;
import org.junit.jupiter.api.Test;

import javax.sql.DataSource;
import java.sql.SQLException;
import java.util.ArrayList;
import java.util.Collections;
import java.util.HashMap;
import java.util.List;
import java.util.Map;
import java.util.Set;

import static org.junit.jupiter.api.Assertions.assertEquals;

class ProductPriceBatchTest {
    @Test
    void givesTheDatabaseOnlyTheDistinctUncachedSkusInEachRequest() throws SQLException {
        JdbcDataSource dataSource = new JdbcDataSource();
        dataSource.setURL("jdbc:h2:mem:product-price-batch");
        try (var database = dataSource.getConnection();
             var setup = database.createStatement()) {
            setup.execute("""
                    CREATE TABLE product_price (
                        sku VARCHAR(32) PRIMARY KEY,
                        cents INTEGER NOT NULL
                    )
                    """);
            setup.executeUpdate("""
                    INSERT INTO product_price VALUES ('A', 4900), ('B', 5200), ('C', 9900)
                    """);
            var priceLoader = new PriceLoader(dataSource);
            LoadingCache<String, Integer> cache = Caffeine.newBuilder()
                    .maximumSize(100)
                    .build(priceLoader);

            assertEquals(Map.of("A", 4900, "B", 5200), cache.getAll(List.of("A", "A", "B")));
            assertEquals(List.of(Set.of("A", "B")), priceLoader.executedQueries);

            assertEquals(Map.of("B", 5200, "C", 9900), cache.getAll(List.of("B", "C", "UNKNOWN")));
            assertEquals(List.of(Set.of("A", "B"), Set.of("C", "UNKNOWN")), priceLoader.executedQueries);

            assertEquals(Map.of("A", 4900, "C", 9900), cache.getAll(List.of("A", "C")));
            assertEquals(2, priceLoader.executedQueries.size());
            System.out.println("Database query keys: " + priceLoader.executedQueries);
        }
    }

    private static final class PriceLoader implements CacheLoader<String, Integer> {
        private final DataSource dataSource;
        private final List<Set<String>> executedQueries = new ArrayList<>();

        PriceLoader(DataSource dataSource) {
            this.dataSource = dataSource;
        }

        @Override
        public Integer load(String key) throws SQLException {
            return loadAll(Set.of(key)).get(key);
        }

        @Override
        public Map<String, Integer> loadAll(Set<? extends String> keys) throws SQLException {
            if (keys.isEmpty()) {
                return Map.of();
            }
            String placeholders = String.join(", ", Collections.nCopies(keys.size(), "?"));
            try (var connection = dataSource.getConnection();
                 var query = connection.prepareStatement(
                         "SELECT sku, cents FROM product_price WHERE sku IN (" + placeholders + ")")) {
                int parameter = 1;
                for (String key : keys) {
                    query.setString(parameter++, key);
                }
                try (var rows = query.executeQuery()) {
                    executedQueries.add(Set.copyOf(keys));
                    Map<String, Integer> prices = new HashMap<>();
                    while (rows.next()) {
                        prices.put(rows.getString("sku"), rows.getInt("cents"));
                    }
                    return prices;
                }
            }
        }
    }
}
