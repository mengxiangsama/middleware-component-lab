import java.io.IOException;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.*;
import java.util.concurrent.*;
import org.apache.lucene.index.*;
import org.apache.lucene.search.IndexSearcher;
import org.apache.lucene.store.FSDirectory;
import org.apache.lucene.util.QueryBuilder;

class VerifyCutover {
    static final String TEXT = "苹果手机";
    static final String OLD = "000123-1", DELETED = "000123-2", RENAMED = "000123-3", NEW = "000123-14";
    static final TitleCatalog.Rules STANDARD = TitleCatalog.Rules.STANDARD;
    static final TitleCatalog.Rules SMART = TitleCatalog.Rules.SMART_CN;

    static void check(boolean ok, String message) {
        if (!ok) throw new AssertionError(message);
    }

    interface Attempt { void run() throws Exception; }

    static void rejects(String reason, Attempt attempt) throws Exception {
        try {
            attempt.run();
        } catch (IllegalArgumentException | IllegalStateException expected) {
            check(reason.equals(expected.getMessage()), expected.toString());
            return;
        }
        throw new AssertionError("expected rejection: " + reason);
    }

    static void mixed(Path root) throws IOException {
        try (var dir = FSDirectory.open(Files.createTempDirectory(root, "mixed-"))) {
            for (var rules : List.of(STANDARD, SMART)) {
                try (var analyzer = rules.analyzer();
                     var writer = new IndexWriter(dir, new IndexWriterConfig(analyzer))) {
                    TitleCatalog.add(writer, rules == STANDARD ? OLD : NEW, "苹果手机 保护套");
                }
            }
            try (var reader = DirectoryReader.open(dir);
                 var standard = STANDARD.analyzer(); var smart = SMART.analyzer()) {
                var search = new IndexSearcher(reader);
                var single = Verify.matches(search, new QueryBuilder(standard).createPhraseQuery("title", TEXT));
                var words = Verify.matches(search, new QueryBuilder(smart).createPhraseQuery("title", TEXT));
                check(reader.numDocs() == 2 && single.equals(Set.of(OLD)) && words.equals(Set.of(NEW)),
                        "mixed " + single + " / " + words);
                System.out.println("PASS mixed directory: standard=" + single + " SmartCN=" + words);
            }
        }
    }

    // Manufacture invalid candidates with correct labels and row counts.
    static Path broken(Path root, TitleCatalog.Plan plan, TitleCatalog.Rules actual,
                       java.util.function.UnaryOperator<String> sku) throws IOException {
        Path path = Files.createTempDirectory(root, "broken-");
        try (var dir = FSDirectory.open(path); var analyzer = actual.analyzer();
             var writer = new IndexWriter(dir, new IndexWriterConfig(analyzer))) {
            for (var row : plan.source().titles().entrySet())
                TitleCatalog.add(writer, sku.apply(row.getKey()), row.getValue());
            writer.setLiveCommitData(plan.metadata().entrySet());
        }
        return path;
    }

    static void verify(Path root) throws Exception {
        mixed(root);
        var titles = new TreeMap<String, String>();
        for (int i = 1; i <= 13; i++) titles.put("000123-" + i, "苹果手机 保护套");
        var first = new TitleCatalog.Snapshot(1, titles);
        var expected = new TreeSet<>(titles.keySet());
        expected.remove(DELETED);
        expected.remove(RENAMED);
        expected.add(NEW);
        titles.remove(DELETED);
        titles.put(RENAMED, "三星手机 保护套");
        titles.put(NEW, "苹果手机 数据线");
        titles.put("000123-15", "苹果 数据线");
        var second = new TitleCatalog.Snapshot(2, titles);
        check(expected.size() == 12, "expected 12 matching SKUs");
        var probes = Map.of(TEXT, Set.copyOf(expected), "三星手机", Set.of(RENAMED));
        var initialProbes = Map.of(TEXT, first.titles().keySet());
        try (var catalog = new TitleCatalog(first)) {
            var start = catalog.plan(STANDARD);
            var original = TitleCatalog.build(root, start);
            catalog.install(start, original, initialProbes);
            var stale = catalog.plan(SMART);
            Path outdated = TitleCatalog.build(root, stale);

            // The removal, rename and new listing arrive before the candidate is published.
            catalog.advance(second);
            rejects("obsolete plan", () -> catalog.install(stale, outdated, initialProbes));
            check(!catalog.serving(start), "old catalog still serving");
            rejects("catalog not ready", () -> catalog.read(view -> view.exact(DELETED)));
            rejects("old source", () -> catalog.advance(first));
            var restore = catalog.plan(STANDARD);
            var current = TitleCatalog.build(root, restore);
            catalog.advance(new TitleCatalog.Snapshot(2, titles)); // replay during build
            rejects("old source", () -> catalog.advance(new TitleCatalog.Snapshot(2, first.titles())));
            catalog.install(restore, current, probes);
            System.out.println("PASS source 1 -> 2: stale candidate blocked, stale reads paused, standard rebuilt");

            var next = catalog.plan(SMART);
            Path good = TitleCatalog.build(root, next);
            rejects("wrong commit metadata", () -> catalog.install(next, current, probes));
            Path incomplete = Files.createTempDirectory(root, "uncommitted-");
            try {
                catalog.install(next, incomplete, probes);
                throw new AssertionError("opened a directory without a commit");
            } catch (IndexNotFoundException expectedMissingIndex) {
                check(catalog.serving(restore), "missing commit disturbed live view");
            }
            Path duplicate = broken(root, next, SMART, sku -> sku.equals(NEW) ? OLD : sku);
            rejects("wrong SKU or title", () -> catalog.install(next, duplicate, probes));
            rejects("missing positive probe", () -> catalog.install(next, good, Map.of()));
            Path mislabeled = broken(root, next, STANDARD, sku -> sku);
            rejects("phrase mismatch", () -> catalog.install(next, mislabeled, probes));
            check(catalog.read(v -> v.plan.rules() == STANDARD && v.phrase(TEXT).equals(expected)),
                    "candidate failure changed live results");
            System.out.println("PASS missing commit, wrong rules, duplicate SKU, missing probe and mislabeled index rejected; live unchanged");

            // One request holds its original pair across the switch.
            var acquired = new CountDownLatch(1);
            var resume = new CountDownLatch(1);
            try (var pool = Executors.newSingleThreadExecutor()) {
                Future<DirectoryReader> old = pool.submit(() -> catalog.read(view -> {
                    acquired.countDown();
                    try {
                        check(resume.await(10, TimeUnit.SECONDS), "release timeout");
                    } catch (InterruptedException e) {
                        Thread.currentThread().interrupt();
                        throw new IOException(e);
                    }
                    check(view.plan.rules() == STANDARD && view.phrase(TEXT).equals(expected), "old request");
                    return view.reader; // test only, for the reference count after release
                }));
                try {
                    check(acquired.await(10, TimeUnit.SECONDS), "acquire timeout");
                    catalog.install(next, good, probes);
                    check(catalog.read(v -> v.plan.rules() == SMART && v.phrase(TEXT).equals(expected)
                            && v.phrase("三星手机").equals(Set.of(RENAMED))
                            && v.exact(OLD) == 1 && v.exact(NEW) == 1 && v.exact(DELETED) == 0
                            && v.exact(RENAMED) == 1 && v.exact("123-1") == 0 && v.phrase("").isEmpty()),
                            "new request");
                } finally {
                    resume.countDown();
                }
                check(old.get(10, TimeUnit.SECONDS).getRefCount() == 0, "retired reader leaked");
            }
            rejects("obsolete plan", () -> catalog.install(next, good, probes));
            check(catalog.serving(next), "plan replay changed serving catalog");
            System.out.println("PASS 12 Apple hits, Samsung=[000123-3], exact SKU keeps zeros; old request finished, reader released");

            try (var reopened = TitleCatalog.View.open(good, next)) {
                reopened.validate(probes);
                check(reopened.exact(DELETED) == 0, "deleted SKU returned");
            }
            try (var unsafe = TitleCatalog.View.open(original, start)) {
                check(unsafe.exact(DELETED) == 1, "old directory should still contain deleted SKU");
            }
            var rollback = catalog.plan(STANDARD);
            rejects("wrong commit metadata", () -> catalog.install(rollback, original, probes));
            check(catalog.serving(next), "bad rollback changed the active index");
            catalog.install(rollback, current, probes);
            check(catalog.read(v -> v.plan.rules() == STANDARD && v.exact(DELETED) == 0
                    && v.phrase(TEXT).equals(expected)), "rollback");
            System.out.println("PASS disk reopen and rollback: old directory would restore 000123-2; source 2 keeps it absent");
        }
    }

    public static void main(String[] args) throws Exception {
        check(org.apache.lucene.util.Version.LATEST.toString().equals("10.6.0"), "Lucene version");
        verify(Path.of(args[0]));
    }
}
