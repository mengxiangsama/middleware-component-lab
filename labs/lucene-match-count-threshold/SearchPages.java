import java.io.IOException;
import java.time.Duration;
import java.util.ArrayList;
import java.util.List;
import java.util.concurrent.Executors;
import java.util.concurrent.atomic.AtomicLong;
import java.util.function.LongSupplier;
import org.apache.lucene.analysis.standard.StandardAnalyzer;
import org.apache.lucene.document.*;
import org.apache.lucene.index.*;
import org.apache.lucene.search.*;
import org.apache.lucene.store.ByteBuffersDirectory;
import org.apache.lucene.util.BytesRef;

class SearchPages {
    private static final Sort ORDER = new Sort(
        new SortField("cents", SortField.Type.LONG),
        new SortField("sku", SortField.Type.STRING));

    // One live document per globally unique SKU. Replace display and sort values together.
    static void put(IndexWriter writer, String sku, long cents, String title, String category)
            throws IOException {
        var d = new Document();
        d.add(new TextField("title", title, Field.Store.NO));
        d.add(new StringField("category", category, Field.Store.NO));
        d.add(new StringField("sku", sku, Field.Store.YES));
        d.add(new SortedDocValuesField("sku", new BytesRef(sku)));
        d.add(new StoredField("cents", cents));
        d.add(new NumericDocValuesField("cents", cents));
        writer.updateDocument(new Term("sku", sku), d);
    }

    record Item(String sku, long cents) {}
    record Page(List<Item> items, Cursor next) {
        boolean hasNext() { return next != null; }
    }

    static Query query(String token, String category) {
        return new BooleanQuery.Builder()
            .add(new TermQuery(new Term("title", token)), BooleanClause.Occur.MUST)
            .add(new TermQuery(new Term("category", category)), BooleanClause.Occur.FILTER)
            .build();
    }

    record Slice(List<Item> items, FieldDoc next) {}

    static Slice slice(IndexSearcher snapshot, Query query, int size, FieldDoc last) throws IOException {
        var hits = snapshot.searchAfter(last,
            query, size + 1, ORDER).scoreDocs;
        var fields = snapshot.storedFields();
        var items = new ArrayList<Item>();
        for (int i = 0; i < Math.min(size, hits.length); i++) {
            var d = fields.document(hits[i].doc);
            items.add(new Item(d.get("sku"), d.getField("cents").numericValue().longValue()));
        }
        return new Slice(List.copyOf(items), hits.length > size ? (FieldDoc) hits[size - 1] : null);
    }

    // Internal handle, never accept doc IDs or sort values supplied by a client.
    static final class Cursor {
        private final Object owner;
        private final FieldDoc last;
        private Cursor(Object owner, FieldDoc last) {
            this.owner = owner;
            this.last = last;
        }
    }

    static final class Session implements AutoCloseable {
        private final SearcherManager manager;
        private final IndexSearcher searcher;
        private final Query query;
        private final int size;
        private final Object owner = new Object();
        private final LongSupplier nanos;
        private final long start;
        private final long ttl;
        private boolean closed;

        Session(SearcherManager manager, String token, String category, int size,
                LongSupplier nanos, Duration lifetime) throws IOException {
            ttl = lifetime.toNanos();
            if (size < 1 || size > 100 || ttl <= 0) throw new IllegalArgumentException();
            this.manager = manager;
            this.size = size;
            this.nanos = nanos;
            query = SearchPages.query(token, category);
            start = nanos.getAsLong();
            searcher = manager.acquire();
        }

        synchronized Page page(Cursor cursor) throws IOException {
            expireIfDue();
            if (closed) throw new IllegalStateException("restart search");
            if (cursor != null && cursor.owner != owner)
                throw new IllegalArgumentException("different session");
            return read(searcher, cursor);
        }

        private Page read(IndexSearcher snapshot, Cursor cursor) throws IOException {
            var result = slice(snapshot, query, size, cursor == null ? null : cursor.last);
            Cursor next = result.next() == null ? null : new Cursor(owner, result.next());
            return new Page(result.items(), next);
        }

        // Call from the owning service's eviction pass too, even when the visitor has left.
        synchronized void expireIfDue() throws IOException {
            if (!closed && nanos.getAsLong() - start >= ttl) close();
        }

        public synchronized void close() throws IOException {
            if (!closed) {
                closed = true;
                manager.release(searcher);
            }
        }
    }

    static void require(boolean ok, String message) {
        if (!ok) throw new AssertionError(message);
    }

    static String expect(Page p, boolean more, String expected) {
        String actual = p.items().stream().map(i -> i.sku() + "@" + i.cents()).toList().toString();
        require(actual.equals(expected) && p.hasNext() == more, actual + " hasNext=" + p.hasNext());
        return actual;
    }

    static void repricing(IndexWriter writer, SearcherManager manager) throws Exception {
        var clock = new AtomicLong();
        var ttl = Duration.ofSeconds(60);
        try (var session = new Session(manager, "scanner", "tools", 2, clock::get, ttl)) {
            var first = session.page(null);
            String head = expect(first, true, "[A@100, B@200]");
            try (var other = new Session(manager, "scanner", "books", 2, clock::get, ttl)) {
                expect(other.page(null), false, "[X@1]");
                try {
                    other.page(first.next());
                    throw new AssertionError("cross-category cursor accepted");
                } catch (IllegalArgumentException expected) {
                    require("different session".equals(expected.getMessage()), "wrong rejection");
                }
            }
            put(writer, "A", 500, "scanner", "tools");
            put(writer, "C", 50, "scanner", "tools");
            writer.commit();
            manager.maybeRefreshBlocking();

            try (var fresh = new Session(manager, "scanner", "tools", 2, clock::get, ttl)) {
                // Deliberately break the contract to demonstrate the failure.
                String mixed = expect(session.read(fresh.searcher, first.next()), false, "[D@400, A@500]");
                var page = fresh.page(null);
                String newHead = expect(page, true, "[C@50, B@200]");
                String newTail = expect(fresh.page(page.next()), false, "[D@400, A@500]");
                System.out.println("mixed=" + head + " -> " + mixed + " duplicate=A missing=C");
                System.out.println("fresh=" + newHead + " -> " + newTail);
            }

            expect(session.page(null), true, head);
            String tail = expect(session.page(first.next()), false, "[C@200, D@400]");
            try (var clients = Executors.newFixedThreadPool(2)) {
                var left = clients.submit(() -> session.page(first.next()));
                var right = clients.submit(() -> session.page(first.next()));
                expect(left.get(), false, tail);
                expect(right.get(), false, tail);
            }
            clock.set(ttl.toNanos() - 1);
            expect(session.page(first.next()), false, tail);
            System.out.println("pinned=" + head + " -> " + tail + " hasNext=false retry=OK parallelRetries=2");

            clock.incrementAndGet();
            try {
                session.page(first.next());
                throw new AssertionError("expired cursor accepted");
            } catch (IllegalStateException expected) {
                require("restart search".equals(expected.getMessage()), "wrong expiry");
            }
            require(session.searcher.getIndexReader().getRefCount() == 0, "old reader retained");
            System.out.println("cross-category=rejected expired=restart oldReaderRefs=0");
        }
    }

    static void abandoned(SearcherManager manager) throws IOException {
        var clock = new AtomicLong();
        try (var abandoned = new Session(manager, "scanner", "tools", 2, clock::get, Duration.ofSeconds(60))) {
            var reader = abandoned.searcher.getIndexReader();
            int initial = reader.getRefCount();
            require(abandoned.page(null).hasNext(), "fixture has no continuation");
            clock.set(Duration.ofSeconds(60).toNanos());
            abandoned.expireIfDue();
            abandoned.expireIfDue();
            require(reader.getRefCount() == initial - 1, "eviction must release exactly once");
            System.out.println("abandoned=evicted releases=1");
        }
    }

    static void manyTies(IndexWriter writer, SearcherManager manager) throws IOException {
        for (int i = 12204; i >= 10000; i--) put(writer, "P" + i, 99, "scanner", "bulk");
        writer.commit();
        manager.maybeRefreshBlocking();
        try (var empty = new Session(manager, "shelf", "bulk", 49, System::nanoTime, Duration.ofMinutes(1));
             var bulk = new Session(manager, "scanner", "bulk", 49, System::nanoTime, Duration.ofMinutes(1))) {
            expect(empty.page(null), false, "[]");
            int pages = 0, seen = 0;
            Cursor cursor = null;
            do {
                Page page = bulk.page(cursor);
                require(++pages <= 45 && page.items().size() == 49, "unexpected page " + pages);
                for (var item : page.items()) {
                    require(item.equals(new Item("P" + (10000 + seen), 99)), "out of sequence at " + seen);
                    seen++;
                }
                cursor = page.next();
            } while (cursor != null);
            require(seen == 2205, "truncated at " + seen);
            System.out.println("empty=0 tied=" + seen + " pages=" + pages + " ordered=P10000..P12204");
        }
    }

    public static void main(String[] args) throws Exception {
        try (var dir = new ByteBuffersDirectory();
             var analyzer = new StandardAnalyzer();
             var writer = new IndexWriter(dir, new IndexWriterConfig(analyzer)
                     .setMergePolicy(NoMergePolicy.INSTANCE))) {
            put(writer, "A", 100, "scanner", "tools");
            put(writer, "C", 200, "scanner", "tools"); // Opposite of SKU order.
            put(writer, "B", 200, "scanner", "tools");
            put(writer, "D", 400, "scanner", "tools");
            put(writer, "X", 1, "scanner", "books");
            put(writer, "Y", 2, "shelf", "tools");
            writer.commit();
            try (var manager = new SearcherManager(writer, null)) {
                repricing(writer, manager);
                abandoned(manager);
                manyTies(writer, manager);
            }
        }
    }
}
