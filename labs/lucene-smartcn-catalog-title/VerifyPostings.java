import java.io.IOException;
import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.file.StandardOpenOption;
import java.util.Map;
import java.util.Set;

import org.apache.lucene.document.*;
import org.apache.lucene.index.*;
import org.apache.lucene.search.TermQuery;
import org.apache.lucene.store.FSDirectory;

/** Store the correct product card while independently varying what customers can search. */
class VerifyPostings {
    static final TitleCatalog.Rules RULES = TitleCatalog.Rules.SMART_CN;
    static final String NEW = "旅行背包", OLD = "蓝牙耳机", CABLE = "usb usb cable";
    static final TitleCatalog.Snapshot SOURCE = new TitleCatalog.Snapshot(5,
            Map.of("phone", "苹果手机保护套", "007", NEW, "009", OLD, "010", CABLE));
    // Deliberately no probe for the renamed SKU, its neighbor or the cable.
    static final Map<String, Set<String>> PROBES = Map.of("苹果手机", Set.of("phone"));

    enum Fault {
        NONE(""), STALE("wrong title terms"), SWAP("wrong title terms"),
        REVERSED("wrong title positions"), GAP("wrong title positions"), REPEATED("wrong title terms"),
        TRUNCATED("missing title terms"), EMPTY_STREAM("missing title terms"),
        EXTRA_SKU("unexpected SKU term"), DISPLAY_SKU("wrong SKU or title");
        final String reason;
        Fault(String reason) { this.reason = reason; }
    }

    static void check(boolean condition, String reason) {
        if (!condition) throw new AssertionError(reason);
    }

    static Path candidate(Path root, Fault fault) throws Exception {
        var path = Files.createTempDirectory(root, "candidate-");
        try (var dir = FSDirectory.open(path); var analyzer = RULES.analyzer();
             var writer = new IndexWriter(dir, new IndexWriterConfig(analyzer)
                     .setMergePolicy(NoMergePolicy.INSTANCE))) {
            TitleCatalog.add(writer, "phone", SOURCE.titles().get("phone"));
            TitleCatalog.add(writer, "gone", OLD);
            writer.commit();
            writer.deleteDocuments(new Term("sku", "gone"));
            for (String sku : new String[]{"007", "009", "010"}) {
                var doc = new Document();
                var title = SOURCE.titles().get(sku);
                boolean target = sku.equals("007");
                doc.add(new StoredField("sku", target && fault == Fault.DISPLAY_SKU ? "7" : sku));
                doc.add(new StringField("sku", sku, Field.Store.NO));
                if (target && fault == Fault.EXTRA_SKU)
                    doc.add(new StringField("sku", "7", Field.Store.NO));
                doc.add(new StoredField("title", title));
                String indexed = switch (fault) {
                    case STALE -> target ? OLD : title;
                    case SWAP -> target ? OLD : sku.equals("009") ? NEW : title;
                    case REVERSED -> sku.equals("010") ? "cable usb usb" : title;
                    case GAP -> sku.equals("010") ? "usb usb，cable" : title;
                    case EMPTY_STREAM -> target ? "" : title;
                    case REPEATED -> sku.equals("010") ? CABLE + " usb" : title;
                    case TRUNCATED -> sku.equals("010") ? "usb usb" : title;
                    default -> title;
                };
                doc.add(new TextField("title", indexed, Field.Store.NO));
                writer.addDocument(doc);
            }
            var plan = new TitleCatalog.Plan(0, SOURCE, RULES);
            writer.setLiveCommitData(plan.metadata().entrySet());
            writer.commit();
        }
        return path;
    }

    static void inspect(Path path, Fault fault) throws Exception {
        try (var v = TitleCatalog.View.open(path, new TitleCatalog.Plan(0, SOURCE, RULES))) {
            check(v.reader.leaves().size() == 2 && v.reader.hasDeletions(), "need two segments and deletion");
            check(v.reader.numDocs() == 4 && v.phrase("苹果手机").equals(Set.of("phone")), "probe");
            // Recreate the former acceptance criteria on every real disk candidate.
            var stored = v.reader.storedFields();
            for (var row : SOURCE.titles().entrySet()) {
                var q = new TermQuery(new Term("sku", row.getKey()));
                var hits = v.search.search(q, 2).scoreDocs;
                check(hits.length == 1 && row.getValue().equals(stored.document(hits[0].doc).get("title")),
                        "SKU lookup and displayed title");
            }
            switch (fault) {
                case STALE -> {
                    check(v.phrase(OLD).equals(Set.of("007", "009")) && v.phrase(NEW).isEmpty(), "rename");
                    System.out.println("CONTROL stored 007=旅行背包, probe=phone, 蓝牙耳机=" + v.phrase(OLD)
                            + ", 旅行背包=" + v.phrase(NEW));
                }
                case SWAP -> check(v.phrase(OLD).equals(Set.of("007"))
                        && v.phrase(NEW).equals(Set.of("009")), "equal result counts but swapped SKUs");
                case REVERSED -> check(v.phrase(CABLE).isEmpty()
                        && v.phrase("cable usb usb").equals(Set.of("010")), "token order");
                case GAP -> check(v.phrase(CABLE).isEmpty() && v.phrase("usb usb，cable").equals(Set.of("010")),
                        "same terms but no longer adjacent");
                case REPEATED -> check(v.phrase(CABLE + " usb").equals(Set.of("010")), "extra occurrence");
                case TRUNCATED -> check(v.phrase("cable").isEmpty(), "missing word");
                case EMPTY_STREAM -> check(v.phrase(NEW).isEmpty(), "empty analyzed input");
                case EXTRA_SKU -> check(v.exact("7") == 1, "unapproved SKU alias");
                case DISPLAY_SKU -> check(v.phrase(NEW).equals(Set.of("7")), "wrong card ID");
                case NONE -> verifyResults(v);
            }
        }
    }

    static void verifyResults(TitleCatalog.View view) throws IOException {
        check(view.phrase(NEW).equals(Set.of("007")) && view.phrase(OLD).equals(Set.of("009"))
                && view.phrase(CABLE).equals(Set.of("010")) && view.exact("007") == 1
                && view.exact("7") == 0 && view.exact("gone") == 0, "approved catalog changed");
    }

    static CatalogRelease release(long number, Path path) {
        return new CatalogRelease(number, SOURCE.revision(), RULES, path.getFileName().toString());
    }

    static void publish(Path root) throws Exception {
        Path clean = candidate(root, Fault.NONE);
        inspect(clean, Fault.NONE);
        var current = release(1, clean);
        current.initialize(root, SOURCE, PROBES);
        try (var catalog = new TitleCatalog(SOURCE)) {
            var original = catalog.plan(RULES);
            catalog.install(original, clean, PROBES);
            var plan = catalog.plan(RULES);
            for (var fault : Fault.values()) {
                if (fault == Fault.NONE) continue;
                var path = candidate(root, fault);
                inspect(path, fault);
                VerifyCutover.rejects(fault.reason, () -> catalog.install(plan, path, PROBES));
                VerifyCutover.rejects(fault.reason, () -> release(2, path).publish(root, SOURCE, PROBES));
                check(catalog.serving(original) && CatalogRelease.current(root).equals(current), "bad cutover");
                catalog.read(v -> { verifyResults(v); return null; });
                System.out.println("PASS blocked " + fault + ", hot view and CURRENT unchanged");
            }
        }
        // A separate store models an old publisher that already selected the bad directory.
        var legacy = Files.createDirectory(root.resolve("legacy"));
        var bad = release(1, candidate(legacy, Fault.STALE));
        Files.writeString(legacy.resolve("CURRENT"), bad.encode(), StandardOpenOption.CREATE_NEW);
    }

    static void repair(Path root) throws Exception {
        try (var good = CatalogRelease.recover(root, SOURCE, PROBES)) {
            verifyResults(good);
        }
        var legacy = root.resolve("legacy");
        var stale = CatalogRelease.current(legacy);
        VerifyCutover.rejects(Fault.STALE.reason, () -> {
            try (var ignored = CatalogRelease.recover(legacy, SOURCE, PROBES)) {
                throw new AssertionError("served stale terms");
            }
        });
        VerifyCutover.rejects(Fault.STALE.reason, () -> stale.publish(legacy, SOURCE, PROBES));
        var next = release(2, TitleCatalog.build(legacy, new TitleCatalog.Plan(2, SOURCE, RULES)));
        check(next.publish(legacy, SOURCE, PROBES), "expected replacement");
        check(!next.publish(legacy, SOURCE, PROBES), "replay moved pointer");
        System.out.println("PASS restart and replay refused stale terms; rebuilt release 2, replay unchanged");
    }

    public static void main(String[] args) throws Exception {
        Path root = Path.of(args[0]);
        switch (args[1]) {
            case "publish" -> publish(root);
            case "repair" -> repair(root);
            case "reopen" -> {
                try (var view = CatalogRelease.recover(root.resolve("legacy"), SOURCE, PROBES)) {
                    check(view.plan.generation() == 2, "wrong release");
                    verifyResults(view);
                    System.out.println("PASS fresh JVM: 旅行背包=[007], 蓝牙耳机=[009], 7=0, gone=0");
                }
            }
            default -> throw new IllegalArgumentException("unknown phase");
        }
    }
}
