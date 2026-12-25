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

    record Product(String sku, String title, long cents) {
        Document document() {
            var doc = product(sku, cents);
            doc.add(new TextField("title", title, Field.Store.YES));
            return doc;
        }

        void replace(IndexWriter writer) throws IOException {
            writer.updateDocument(new Term("sku", sku), document());
        }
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
                       String phase, String title) throws Exception {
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
            for (var word : List.of("charger", "adapter")) {
                var query = new TermQuery(new Term("title", word));
                boolean expected = title != null && title.endsWith(word);
                check(searcher.count(query) == (expected ? 1 : 0), phase + " " + word);
                var withinBudget = new BooleanQuery.Builder()
                    .add(query, BooleanClause.Occur.MUST)
                    .add(LongPoint.newRangeQuery("price_filter", 0, 300), BooleanClause.Occur.FILTER)
                    .build();
                check(searcher.count(withinBudget) == (expected ? affordable : 0), phase + " budget");
                if (expected) {
                    var hit = searcher.search(query, 1).scoreDocs[0];
                    var doc = searcher.storedFields().document(hit.doc);
                    check("000042".equals(doc.get("sku")) && title.equals(doc.get("title")), doc);
                    check(doc.getField("price_display").numericValue().longValue() == order.stream()
                        .filter(row -> row.sku().equals("000042")).findFirst().orElseThrow().display(), doc);
                }
            }
            check(searcher.count(new TermQuery(new Term("title", "cable"))) == 1, phase);
            System.out.println(phase + ": " + actual + ", at or below 300 cents=" + count + ", title=" + title);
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
            new Product("000042", "USB charger", 700).replace(writer);
            new Product("000043", "USB cable", 500).replace(writer);
            expect(manager, List.of(b, aOld), 0, "initial", "USB charger");

            writer.updateNumericDocValue(a, "price_sort", 200);
            expect(manager, List.of(new Row("000042", 200, 700), b), 0, "DocValues-only", "USB charger");

            writer.updateDocument(a, product("000042", 200));
            var discounted = List.of(new Row("000042", 200, 200), b);
            expect(manager, discounted, 1, "price fields only", null);

            var snapshot = new Product("000042", "USB charger", 200);
            snapshot.replace(writer);
            expect(manager, discounted, 1, "restored", snapshot.title());
            snapshot.replace(writer);
            expect(manager, discounted, 1, "replayed", snapshot.title());

            var renamed = new Product("000042", "compact adapter", 600);
            renamed.replace(writer);
            expect(manager, List.of(b, new Row("000042", 600, 600)), 0, "renamed", renamed.title());
        }
        System.out.println("PASS: sorting, filtering and displayed cents agree after document replacement");
    }
}
