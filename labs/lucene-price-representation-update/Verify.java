import java.io.IOException;
import java.util.List;
import org.apache.lucene.analysis.standard.StandardAnalyzer;
import org.apache.lucene.document.*;
import org.apache.lucene.index.*;
import org.apache.lucene.search.*;
import org.apache.lucene.store.ByteBuffersDirectory;

class Verify {
    static Document product(String sku, long cents) {
        var d = new Document();
        d.add(new StringField("sku", sku, Field.Store.YES));
        d.add(new NumericDocValuesField("price_sort", cents));
        d.add(new LongPoint("price_filter", cents));
        d.add(new StoredField("price_display", cents));
        return d;
    }

    record Row(String sku, long sort, long display) {}

    static List<Row> rows(IndexSearcher searcher) throws IOException {
        var sorted = searcher.search(new MatchAllDocsQuery(), 10,
            new Sort(new SortField("price_sort", SortField.Type.LONG)));
        var store = searcher.storedFields();
        var result = new java.util.ArrayList<Row>();
        for (var hit : sorted.scoreDocs) {
            var d = store.document(hit.doc);
            result.add(new Row(d.get("sku"), (Long) ((FieldDoc) hit).fields[0],
                d.getField("price_display").numericValue().longValue()));
        }
        return List.copyOf(result);
    }

    static long countAffordable(IndexSearcher searcher) throws IOException {
        return searcher.count(LongPoint.newRangeQuery("price_filter", 0, 300));
    }

    static void check(boolean b, Object details) {
        if (!b) throw new AssertionError(details);
    }

    static void expect(SearcherManager manager, List<Row> order, int affordable,
                       String phase) throws Exception {
        manager.maybeRefreshBlocking();
        var searcher = manager.acquire();
        try {
            var actual = rows(searcher);
            var count = countAffordable(searcher);
            check(actual.equals(order) && count == affordable, phase + " " + actual + "/" + count);
            if (affordable > 0) {
                var hits = searcher.search(LongPoint.newRangeQuery("price_filter", 0, 300), 10);
                var sku = searcher.storedFields().document(hits.scoreDocs[0].doc).get("sku");
                check(sku.equals("000042"), sku);
            }
            System.out.println(phase + ": " + actual + ", at or below 300 cents=" + count);
        } finally {
            manager.release(searcher);
        }
    }

    public static void main(String[] args) throws Exception {
        try (var dir = new ByteBuffersDirectory(); var analyzer = new StandardAnalyzer();
             var writer = new IndexWriter(dir, new IndexWriterConfig(analyzer));
             var manager = new SearcherManager(writer, new SearcherFactory())) {
            var a = new Term("sku", "000042");
            var aOld = new Row("000042", 700, 700);
            var b = new Row("000043", 500, 500);
            writer.addDocument(product("000042", 700));
            writer.addDocument(product("000043", 500));
            expect(manager, List.of(b, aOld), 0, "initial");

            writer.updateNumericDocValue(a, "price_sort", 200);
            expect(manager, List.of(new Row("000042", 200, 700), b), 0, "DocValues-only");

            writer.updateDocument(a, product("000042", 200));
            expect(manager, List.of(new Row("000042", 200, 200), b), 1, "full replacement");
        }
        System.out.println("PASS: sorting, filtering and displayed cents agree after document replacement");
    }
}
