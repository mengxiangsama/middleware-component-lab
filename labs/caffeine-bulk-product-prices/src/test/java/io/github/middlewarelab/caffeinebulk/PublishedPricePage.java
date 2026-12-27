package io.github.middlewarelab.caffeinebulk;

import com.github.benmanes.caffeine.cache.CacheLoader;
import com.github.benmanes.caffeine.cache.Caffeine;
import com.github.benmanes.caffeine.cache.LoadingCache;

import java.sql.Connection;
import java.sql.SQLException;
import java.util.Collections;
import java.util.HashMap;
import java.util.List;
import java.util.Map;
import java.util.OptionalInt;
import java.util.Set;
import java.util.concurrent.CompletionException;

/** One public catalog. All writers lock its head and advance it in the price transaction. */
final class PublishedPricePage {
    record Page(long generation, long revision, Map<String, OptionalInt> bySku) {}
    private record Version(long generation, long revision) {}
    private record Key(Version version, String sku) {}

    static final class RevisionChanged extends RuntimeException {
        RevisionChanged(Version expected, Version actual) {
            super("catalog changed from " + expected + " to " + actual);
        }
    }

    @FunctionalInterface
    interface Connections {
        Connection open() throws SQLException; // fresh connection, no ambient transaction
    }

    private final Connections connections;
    private final LoadingCache<Key, OptionalInt> cache;

    PublishedPricePage(Connections connections) {
        this.connections = connections;
        cache = Caffeine.newBuilder().maximumSize(100).build(new Loader());
    }

    Page read(List<String> skus) throws SQLException {
        var request = List.copyOf(skus);
        if (request.size() > 100) throw new IllegalArgumentException("page too large");
        try {
            return readOnce(request);
        } catch (RevisionChanged changed) {
            return readOnce(request); // One whole-page retry, including previous hits.
        }
    }

    private Page readOnce(List<String> skus) throws SQLException {
        Version version;
        try (var db = connections.open()) {
            version = head(db, false);
        }
        var keys = skus.stream().map(sku -> new Key(version, sku)).toList();
        Map<String, OptionalInt> page = new HashMap<>();
        try {
            cache.getAll(keys).forEach((key, value) -> page.put(key.sku(), value));
        } catch (CompletionException failure) {
            if (failure.getCause() instanceof SQLException sql) throw sql;
            throw failure;
        }
        return new Page(version.generation(), version.revision(), Map.copyOf(page));
    }

    private static Version head(Connection db, boolean lock) throws SQLException {
        var sql = "SELECT generation, revision FROM price_head WHERE id = 1" + (lock ? " FOR UPDATE" : "");
        try (var statement = db.createStatement(); var rows = statement.executeQuery(sql)) {
            if (!rows.next()) throw new SQLException("catalog head missing");
            return new Version(rows.getLong(1), rows.getLong(2));
        }
    }

    private final class Loader implements CacheLoader<Key, OptionalInt> {
        @Override public OptionalInt load(Key key) throws SQLException {
            return loadAll(Set.of(key)).get(key);
        }

        @Override public Map<Key, OptionalInt> loadAll(Set<? extends Key> keys) throws SQLException {
            if (keys.isEmpty()) return Map.of();
            Version expected = keys.iterator().next().version();
            if (keys.stream().anyMatch(k -> !expected.equals(k.version())))
                throw new IllegalArgumentException("mixed catalog revisions");
            try (var db = connections.open()) {
                db.setTransactionIsolation(Connection.TRANSACTION_READ_COMMITTED);
                db.setAutoCommit(false);
                try {
                    Version locked = head(db, true);
                    if (!locked.equals(expected)) throw new RevisionChanged(expected, locked);
                    var results = prices(db, keys, expected);
                    db.commit();
                    return results;
                } catch (SQLException | RuntimeException failure) {
                    try {
                        db.rollback();
                    } catch (SQLException rollback) {
                        failure.addSuppressed(rollback);
                    }
                    throw failure;
                }
            }
        }
    }

    private static Map<Key, OptionalInt> prices(Connection db, Set<? extends Key> keys, Version version)
            throws SQLException {
        String params = String.join(", ", Collections.nCopies(keys.size(), "(CAST(? AS VARCHAR))"));
        // Keep the requested spelling even when the database matches multiple aliases.
        String sql = "SELECT r.requested, p.sku, p.cents FROM product_price p "
                + "JOIN (VALUES " + params + ") r(requested) ON p.sku = r.requested";
        Map<Key, OptionalInt> prices = new HashMap<>();
        try (var query = db.prepareStatement(sql)) {
            int i = 1;
            for (var key : keys) query.setString(i++, key.sku());
            try (var rows = query.executeQuery()) {
                while (rows.next()) {
                    var key = new Key(version, rows.getString("sku"));
                    if (!key.sku().equals(rows.getString("requested")))
                        throw new SQLException("unexpected price key");
                    Integer cents = rows.getObject("cents", Integer.class);
                    prices.put(key, cents == null ? OptionalInt.empty() : OptionalInt.of(cents));
                }
            }
        }
        return prices;
    }
}
