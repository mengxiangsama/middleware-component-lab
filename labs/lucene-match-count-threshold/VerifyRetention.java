import java.io.IOException;
import java.nio.file.*;
import java.util.*;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicInteger;
import org.apache.lucene.analysis.standard.StandardAnalyzer;
import org.apache.lucene.index.*;
import org.apache.lucene.store.FSDirectory;
import org.apache.lucene.store.LockObtainFailedException;

class VerifyRetention extends VerifyRestart {
    static final SavedPages.Scope OTHER = new SavedPages.Scope("visitor", 7, "scanner", "tools", 2);
    final RetainedCatalog catalog;

    VerifyRetention(Path work) {
        super(work);
        catalog = new RetainedCatalog(work, clock::get);
    }

    RetainedCatalog.Edition publish(SnapshotDeletionPolicy policy, long until) throws IOException {
        var pin = policy.snapshot();
        try {
            return catalog.publish(pin, until);
        } finally {
            policy.release(pin);
        }
    }

    // This separate JVM has its own clock at the edition deadline and no open readers.
    static void reaper(String[] args) throws IOException {
        var view = new SavedPages.View(UUID.fromString(args[4]), args[5]);
        var edition = new RetainedCatalog.Edition(UUID.fromString(args[3]), view,
                Long.parseLong(args[6]), Arrays.asList(args).subList(7, args.length));
        var worker = new RetainedCatalog(Path.of(args[1]), edition::cutoff);
        String actual;
        try {
            actual = worker.collect(edition).name();
        } catch (LockObtainFailedException busy) {
            actual = "BUSY";
        }
        check(actual.equals(args[2]), "reaper expected " + args[2] + " got " + actual);
    }

    void compete(RetainedCatalog.Edition e, String expected) {
        var command = new ArrayList<>(List.of(Path.of(System.getProperty("java.home"), "bin", "java").toString(),
                "-cp", System.getProperty("java.class.path"), "VerifyRetention", "collect", work.toString(),
                expected, e.id().toString(), e.view().folder().toString(), e.view().commit(),
                Long.toString(e.cutoff())));
        command.addAll(e.files());
        try {
            var child = new ProcessBuilder(command).inheritIO().start();
            try {
                check(child.waitFor(15, TimeUnit.SECONDS), "reaper timed out");
                check(child.exitValue() == 0, "unexpected reaper result " + expected);
            } finally {
                if (child.isAlive()) child.destroyForcibly().waitFor();
            }
        } catch (IOException | InterruptedException failure) {
            throw new AssertionError(failure);
        }
    }

    void run() throws Exception {
        var policy = new SnapshotDeletionPolicy(new KeepOnlyLastCommitDeletionPolicy());
        RetainedCatalog.Edition old, fresh;
        try (var dir = FSDirectory.open(work.resolve("live"));
             var analyzer = new StandardAnalyzer();
             var writer = new IndexWriter(dir, new IndexWriterConfig(analyzer).setIndexDeletionPolicy(policy))) {
            seed(writer, 200);
            old = publish(policy, END);
            SearchPages.put(writer, "C", 50, "scanner", "tools");
            writer.commit();
            fresh = publish(policy, END + 30_000);
        }
        check(policy.getSnapshotCount() == 0, "leaked pin");
        Path active = catalog.active(old.id()), retired = catalog.retired(old.id());
        var early = catalog.first(old, SHOP, START + 10_000);
        var late = catalog.first(old, OTHER, END + 30_000);
        expect(early, true, "[A@100, B@200]");
        expect(late, true, "[A@100, B@200]");
        check(!early.next().session().equals(late.next().session()), "session reused");

        clock.set(START + 10_000);
        refused("expired", () -> catalog.resume(old, early.next(), SHOP));
        check(catalog.collect(old) == RetainedCatalog.Result.KEEP, "early deletion");
        var second = catalog.resume(old, late.next(), OTHER);
        String middle = expect(second, true, "[C@200, D@200]");
        System.out.println("RETAIN t=10s firstSession=expired shared=KEEP secondSession=" + middle);

        var forged = new RetainedCatalog.Edition(old.id(), old.view(), START, old.files());
        refused("edition mismatch", () -> catalog.collect(forged));
        clock.set(END - 1);
        check(catalog.collect(old) == RetainedCatalog.Result.KEEP, "last millisecond lost");
        String tail = expect(catalog.resume(old, second.next(), OTHER), false, "[E@200, F@400]");
        System.out.println("RETAIN changedDeadline=refused remaining=1ms last=" + tail);

        // SavedPages.valid runs once before opening and again inside the reader after search.
        var ticks = new AtomicInteger();
        var slow = new RetainedCatalog(work, () -> {
            if (ticks.incrementAndGet() == 2) {
                clock.set(END);
                compete(old, "BUSY");
                check(Files.isDirectory(active) && Files.notExists(retired), "removed while reading");
            }
            return clock.get();
        });
        refused("expired", () -> slow.resume(old, late.next(), OTHER));
        check(ticks.get() == 2, "did not cross deadline inside read");
        refused("expired", () -> catalog.resume(old, second.next(), OTHER));
        refused("expired", () -> catalog.first(old, SHOP, END + 1));
        System.out.println("RETAIN t=60s otherJVM=BUSY slowReply=refused resume=refused first=refused");

        compete(old, "RETIRED"); // Worker exits before unlinking any files.
        check(Files.notExists(active) && Files.isDirectory(retired), "not detached");
        refused("unavailable", () -> catalog.resume(old, late.next(), OTHER));
        Path ticket = new SavedPages(retired, clock::get).ticket(early.next());
        check(Files.exists(ticket), "missing ticket before purge");
        Files.createDirectory(active);
        refused("two directories", () -> catalog.collect(old));
        Files.delete(active);
        Path marker = retired.resolve("manifest");
        Files.writeString(marker, "truncated");
        refused("edition mismatch", () -> catalog.collect(old));
        Files.writeString(marker, old.manifest());
        Path foreign = retired.resolve("view-" + old.view().folder()).resolve("foreign");
        Files.writeString(foreign, "unlisted");
        refused("unexpected index file", () -> catalog.collect(old));
        check(Files.exists(ticket) && Files.exists(foreign), "partial purge on unlisted file");
        Files.delete(foreign);
        Path link = Files.createSymbolicLink(retired.resolve(UUID.randomUUID() + "-2.page"),
                catalog.active(fresh.id()).resolve("manifest").toAbsolutePath());
        refused("unexpected file", () -> catalog.collect(old));
        check(Files.exists(ticket) && Files.isSymbolicLink(link), "partial purge on symlink");
        Files.delete(link);
        System.out.println("RETAIN released=RETIRED oldHandle=unavailable bothDirs=refused"
                + " badManifest=refused unlisted=kept symlink=kept");

        Files.delete(ticket); // Simulate interruption partway through unlinking known files.
        compete(old, "PURGED");
        check(Files.notExists(active) && Files.notExists(retired), "left old data");
        check(catalog.collect(old) == RetainedCatalog.Result.ABSENT, "repeat collection");
        check(catalog.collect(fresh) == RetainedCatalog.Result.KEEP, "removed new edition");
        String changed = expect(catalog.first(fresh, SHOP, END + 5_000), true, "[C@50, A@100]");
        System.out.println("RETAIN partialRetry=PURGED again=ABSENT newEdition=" + changed + " pins=0");
    }

    public static void main(String[] args) throws Exception {
        if (args[0].equals("collect")) reaper(args);
        else new VerifyRetention(Files.createDirectory(Path.of(args[0]).resolve("catalog"))).run();
    }
}
