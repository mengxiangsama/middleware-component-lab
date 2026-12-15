import com.github.benmanes.caffeine.cache.Cache;
import com.github.benmanes.caffeine.cache.Caffeine;
import java.math.BigDecimal;
import java.sql.Connection;
import java.sql.SQLException;
import java.util.List;

/** One fixed public catalog query. All of its inputs share the same publication boundary. */
final class PriceCache {
    record Page(long generation, List<PriceResponse.Card> cards) {
        Page {
            cards = List.copyOf(cards);
        }
    }

    @FunctionalInterface
    interface Loader {
        List<PriceResponse.Card> load(Connection snapshot) throws Exception;
    }

    static final class MissingRevision extends SQLException {
        MissingRevision() { super("No publication revision for the public catalog"); }
    }

    private final Cache<Long, Page> pages = Caffeine.newBuilder().maximumSize(4).build();
    private final Loader loader;

    PriceCache(Loader loader) {
        this.loader = loader;
    }

    private static long revision(Connection db) throws SQLException {
        try (var q = db.prepareStatement(
                "SELECT generation FROM price_catalog_revision WHERE scope_id=1");
             var row = q.executeQuery()) {
            if (!row.next()) throw new MissingRevision();
            return row.getLong(1);
        }
    }

    Page read() throws Exception {
        Page loaded;
        try (var db = PriceResponse.db()) {
            db.setTransactionIsolation(Connection.TRANSACTION_REPEATABLE_READ);
            db.setReadOnly(true);
            db.setAutoCommit(false);
            try {
                long version = revision(db); // This consistent read establishes the snapshot.
                Page cached = pages.getIfPresent(version);
                if (cached != null) {
                    db.commit();
                    return cached;
                }
                loaded = new Page(version, loader.load(db));
                db.commit();
            } catch (Exception failure) {
                db.rollback();
                throw failure;
            }
        }
        // A later revision may already be cached. Never replace a shared "latest" entry.
        pages.put(loaded.generation(), loaded);
        return loaded;
    }

    // Caller owns the transaction. This example edits the price/status of an already linked SKU.
    static boolean stage(Connection db, long sku, long expected, BigDecimal price, boolean listed)
            throws SQLException {
        if (db.getAutoCommit()) throw new IllegalStateException("transaction required");
        try (var q = db.prepareStatement("""
                UPDATE sku SET mall_price=?, mall_status=?, price_state='PUBLISHED',
                               price_version=price_version+1
                WHERE id=? AND price_version=? AND spu_id IS NOT NULL
                """)) {
            q.setBigDecimal(1, price);
            q.setBoolean(2, listed);
            q.setLong(3, sku);
            q.setLong(4, expected);
            if (q.executeUpdate() == 0) return false;
        }
        try (var q = db.prepareStatement(
                "UPDATE price_catalog_revision SET generation=generation+1 WHERE scope_id=1")) {
            if (q.executeUpdate() != 1) throw new MissingRevision();
        }
        return true;
    }

    static boolean publish(long sku, long expected, BigDecimal price, boolean listed) throws Exception {
        try (var db = PriceResponse.db()) {
            db.setAutoCommit(false);
            try {
                boolean changed = stage(db, sku, expected, price, listed);
                db.commit();
                return changed;
            } catch (Exception failure) {
                db.rollback();
                throw failure;
            }
        }
    }
}
