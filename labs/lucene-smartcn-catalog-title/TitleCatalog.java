import java.io.IOException;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.*;
import org.apache.lucene.analysis.Analyzer;
import org.apache.lucene.analysis.cn.smart.SmartChineseAnalyzer;
import org.apache.lucene.analysis.standard.StandardAnalyzer;
import org.apache.lucene.document.*;
import org.apache.lucene.index.*;
import org.apache.lucene.search.*;
import org.apache.lucene.store.FSDirectory;
import org.apache.lucene.util.QueryBuilder;

/** A local, single-process catalog. Only the small test catalog is enumerated in full. */
final class TitleCatalog implements AutoCloseable {
    enum Rules {
        STANDARD, SMART_CN;
        Analyzer analyzer() {
            return this == SMART_CN ? new SmartChineseAnalyzer() : new StandardAnalyzer();
        }
    }

    record Snapshot(long revision, Map<String, String> titles) {
        Snapshot { titles = Map.copyOf(titles); }
    }

    record Plan(long generation, Snapshot source, Rules rules) {
        Map<String, String> metadata() {
            return Map.of("source", Long.toString(source.revision()), "rules", rules.name(),
                          "schema", "sku-title/1", "lucene", "10.6.0");
        }
    }

    static void add(IndexWriter writer, String sku, String title) throws IOException {
        var doc = new Document();
        doc.add(new StringField("sku", sku, Field.Store.YES));
        doc.add(new TextField("title", title, Field.Store.YES));
        writer.addDocument(doc);
    }

    // Always build a new, unpublished directory. Never mix token streams in the live one.
    static Path build(Path root, Plan plan) throws IOException {
        var path = Files.createTempDirectory(root, "candidate-");
        try (var dir = FSDirectory.open(path); var analyzer = plan.rules().analyzer();
             var writer = new IndexWriter(dir, new IndexWriterConfig(analyzer)
                     .setOpenMode(IndexWriterConfig.OpenMode.CREATE).setCommitOnClose(false))) {
            for (var row : plan.source().titles().entrySet()) add(writer, row.getKey(), row.getValue());
            writer.setLiveCommitData(plan.metadata().entrySet());
            writer.commit();
        }
        return path;
    }

    static final class View implements AutoCloseable {
        final FSDirectory dir;
        final DirectoryReader reader;
        final IndexSearcher search;
        final Analyzer analyzer;
        final Plan plan;
        private int users;

        private View(FSDirectory dir, DirectoryReader reader, Plan plan) {
            this.dir = dir;
            this.reader = reader;
            this.search = new IndexSearcher(reader);
            this.analyzer = plan.rules().analyzer();
            this.plan = plan;
        }

        static View open(Path path, Plan plan) throws IOException {
            var dir = FSDirectory.open(path);
            try {
                var reader = DirectoryReader.open(dir);
                try {
                    if (!reader.getIndexCommit().getUserData().equals(plan.metadata()))
                        throw new IllegalArgumentException("wrong commit metadata");
                    return new View(dir, reader, plan);
                } catch (Throwable e) {
                    reader.close();
                    throw e;
                }
            } catch (Throwable e) {
                dir.close();
                throw e;
            }
        }

        int exact(String sku) throws IOException {
            return search.count(new TermQuery(new Term("sku", sku)));
        }

        Set<String> phrase(String text) throws IOException {
            var query = new QueryBuilder(analyzer).createPhraseQuery("title", text);
            if (query == null) return Set.of();
            var result = new TreeSet<String>();
            var stored = reader.storedFields();
            for (var hit : search.search(query, Math.max(1, reader.numDocs())).scoreDocs)
                result.add(stored.document(hit.doc).get("sku"));
            return result;
        }

        void validate(Map<String, Set<String>> probes) throws IOException {
            if (probes.values().stream().noneMatch(hit -> !hit.isEmpty()))
                throw new IllegalArgumentException("missing positive probe");
            var titles = plan.source().titles();
            if (reader.numDocs() != titles.size()) throw new IllegalArgumentException("wrong size");
            var stored = reader.storedFields();
            for (var row : titles.entrySet()) {
                var query = new TermQuery(new Term("sku", row.getKey()));
                var hits = search.search(query, 2).scoreDocs;
                if (hits.length != 1 || !row.getValue().equals(stored.document(hits[0].doc).get("title")))
                    throw new IllegalArgumentException("wrong SKU or title");
            }
            for (var probe : probes.entrySet()) {
                if (!phrase(probe.getKey()).equals(probe.getValue()))
                    throw new IllegalArgumentException("phrase mismatch");
            }
        }

        public void close() throws IOException {
            try (dir; reader; analyzer) { /* reverse acquisition order */ }
        }
    }

    private Snapshot source;
    private long generation;
    private View live;
    private boolean closed;

    TitleCatalog(Snapshot source) { this.source = source; }

    // Accept only complete snapshots with a trusted, strictly increasing business revision.
    synchronized void advance(Snapshot next) {
        if (!closed && source.equals(next)) return; // identical replay keeps valid plans usable
        if (closed || next.revision() <= source.revision()) throw new IllegalArgumentException("old source");
        source = next;
    }

    synchronized Plan plan(Rules rules) {
        if (closed) throw new IllegalStateException("closed");
        return new Plan(generation, source, rules);
    }

    synchronized boolean serving(Plan plan) {
        return live != null && live.plan.source() == source && live.plan.equals(plan);
    }

    void install(Plan plan, Path candidate, Map<String, Set<String>> probes) throws IOException {
        View next = View.open(candidate, plan);
        View retired;
        boolean installed = false;
        try {
            next.validate(probes); // slow part outside the publication lock
            synchronized (this) {
                if (closed || plan.generation() != generation || plan.source() != source)
                    throw new IllegalStateException("obsolete plan");
                retired = live != null && live.users == 0 ? live : null;
                live = next; // reader and analyzer change together
                generation++;
                installed = true;
            }
        } finally {
            if (!installed) next.close();
        }
        // A cleanup error here is after publication. Check serving(plan) before retrying.
        if (retired != null) retired.close();
    }

    @FunctionalInterface interface Request<T> { T run(View view) throws IOException; }

    // Keep the view inside the callback. Do not return a reader or lazily evaluated hits.
    <T> T read(Request<T> request) throws IOException {
        View view;
        synchronized (this) {
            if (closed || live == null || live.plan.source() != source)
                throw new IllegalStateException("catalog not ready");
            view = live;
            view.users++;
        }
        try {
            return request.run(view);
        } finally {
            boolean release;
            synchronized (this) { release = --view.users == 0 && view != live; }
            if (release) view.close();
        }
    }

    public void close() throws IOException {
        View last;
        synchronized (this) {
            closed = true;
            last = live != null && live.users == 0 ? live : null;
            live = null;
        }
        if (last != null) last.close();
    }
}
