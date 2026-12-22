import java.io.IOException;
import java.nio.file.*;
import java.util.List;
import java.util.UUID;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.Executors;
import java.util.concurrent.atomic.AtomicLong;
import org.apache.lucene.analysis.standard.StandardAnalyzer;
import org.apache.lucene.index.*;
import org.apache.lucene.search.IndexSearcher;
import org.apache.lucene.store.FSDirectory;

class VerifyRestart {
    static final SavedPages.Scope SHOP = new SavedPages.Scope("buyer", 7, "scanner", "tools", 2);
    static final long START = 1_800_000_000_000L;
    static final long END = START + 60_000;
    static final AtomicLong clock = new AtomicLong(START);
    final Path work;
    final SavedPages pages;

    VerifyRestart(Path work) {
        this.work = work;
        pages = new SavedPages(work, clock::get);
    }

    static void check(boolean ok, String why) {
        if (!ok) throw new AssertionError(why);
    }

    static String expect(SavedPages.Page page, boolean more, String expected) {
        String actual = page.items().stream().map(i -> i.sku() + "@" + i.cents()).toList().toString();
        check(actual.equals(expected) && (page.next() != null) == more, actual + " next=" + page.next());
        return actual;
    }

    static void seed(IndexWriter writer, long c) throws Exception {
        SearchPages.put(writer, "A", 100, "scanner", "tools");
        SearchPages.put(writer, "E", 200, "scanner", "tools");
        SearchPages.put(writer, "D", 200, "scanner", "tools");
        writer.flush();
        SearchPages.put(writer, "C", c, "scanner", "tools");
        SearchPages.put(writer, "B", 200, "scanner", "tools");
        SearchPages.put(writer, "F", 400, "scanner", "tools");
        SearchPages.put(writer, "X", 1, "scanner", "books");
        SearchPages.put(writer, "Y", 2, "shelf", "tools");
        writer.commit();
    }

    // Exercise a second request against the same frozen view without sharing continuations.
    void separateSession(SavedPages.View view, SavedPages.Handle original) throws Exception {
        var other = pages.first(view, SHOP, END);
        expect(other, true, "[A@100, B@200]");
        check(!other.next().session().equals(original.session()), "shared session");
        Files.writeString(work.resolve("other-client"), other.next().session().toString());
        Path target = pages.ticket(original);
        byte[] saved = Files.readAllBytes(target);
        Files.write(target, Files.readAllBytes(pages.ticket(other.next())));
        refused("wrong cursor", () -> pages.resume(original, SHOP));
        Files.write(target, saved);
    }

    void prepare() throws Exception {
        var policy = new SnapshotDeletionPolicy(new KeepOnlyLastCommitDeletionPolicy());
        try (var dir = FSDirectory.open(work.resolve("live"));
             var analyzer = new StandardAnalyzer();
             var writer = new IndexWriter(dir, new IndexWriterConfig(analyzer).setIndexDeletionPolicy(policy))) {
            seed(writer, 200);
            SavedPages.View archived;
            var commit = policy.snapshot();
            String filename = commit.getSegmentsFileName();
            try {
                archived = pages.publish(commit);
            } finally {
                policy.release(commit);
            }
            check(policy.getSnapshotCount() == 0, "pin leak");
            var page = pages.first(archived, SHOP, END);
            String head = expect(page, true, "[A@100, B@200]");
            check(page.next().page() == 2, "wrong handle");
            separateSession(archived, page.next());
            // Stand-in for a caller retaining only its opaque continuation.
            Files.writeString(work.resolve("client"), page.next().session().toString());
            System.out.println("RESTART first=" + head + " next=2 pins=0 swappedSession=refused");

            SearchPages.put(writer, "A", 500, "scanner", "tools");
            SearchPages.put(writer, "C", 50, "scanner", "tools");
            SearchPages.put(writer, "D", 250, "scanner", "tools");
            SearchPages.put(writer, "E", 300, "scanner", "tools");
            writer.forceMerge(1);
            writer.commit();
            writer.deleteUnusedFiles();
            check(!Files.exists(work.resolve("live").resolve(filename)), "old commit retained on live index");
            try (var current = DirectoryReader.open(dir)) {
                var results = SearchPages.slice(new IndexSearcher(current),
                        SearchPages.query("scanner", "tools"), 6, null);
                String live = expect(new SavedPages.Page(results.items(), null), false,
                        "[C@50, B@200, D@250, E@300, F@400, A@500]");
                check(current.leaves().size() == 1, "expected one segment");
                System.out.println("RESTART live=" + live + " segments=1 oldCommitGone=true");
            }
            System.out.flush();
            Runtime.getRuntime().halt(73); // No reader, writer or application shutdown callbacks.
        }
    }

    SavedPages.Handle handle(int page) throws IOException {
        return new SavedPages.Handle(UUID.fromString(Files.readString(work.resolve("client"))), page);
    }

    void resume() throws Exception {
        clock.set(START + 20_000);
        var h = handle(2);
        var start = new CountDownLatch(1);
        try (var pool = Executors.newFixedThreadPool(2)) {
            var a = pool.submit(() -> { start.await(); return pages.resume(h, SHOP); });
            var b = pool.submit(() -> { start.await(); return pages.resume(h, SHOP); });
            start.countDown();
            var second = a.get();
            String middle = expect(second, true, "[C@200, D@200]");
            check(second.equals(b.get()) && second.next().equals(handle(3)), "retry changed continuation");
            System.out.println("RESTART second=" + middle + " parallel=2 sameNext=3");
        }
        // The next boundary exists, but the caller only has the handle for page two.
        System.out.flush();
        Runtime.getRuntime().halt(74);
    }

    interface Action { void run() throws Exception; }
    static void refused(String reason, Action action) throws Exception {
        try {
            action.run();
            throw new AssertionError("expected " + reason);
        } catch (IOException e) {
            check(reason.equals(e.getMessage()), reason + " got " + e);
        }
    }

    void checkIdentity(SavedPages.Handle h) throws Exception {
        Path saved;
        try (var dirs = Files.list(work)) {
            var found = dirs.filter(p -> p.getFileName().toString().startsWith("view-")).toList();
            check(found.size() == 1, "unexpected views");
            saved = found.getFirst();
        }
        Path away = work.resolve("saved-away");
        Files.move(saved, away);
        refused("missing snapshot", () -> pages.resume(h, SHOP));
        // A replacement catalog can have the same segments filename, query and count.
        try (var other = FSDirectory.open(saved);
             var writer = new IndexWriter(other, new IndexWriterConfig(new StandardAnalyzer()))) {
            seed(writer, 75);
        }
        try (var oldDir = FSDirectory.open(away); var wrongDir = FSDirectory.open(saved);
             var old = DirectoryReader.open(oldDir); var wrong = DirectoryReader.open(wrongDir)) {
            String segments = old.getIndexCommit().getSegmentsFileName();
            check(segments.equals(wrong.getIndexCommit().getSegmentsFileName()), "different generations");
            var query = SearchPages.query("scanner", "tools");
            check(new IndexSearcher(old).count(query) == 6 && new IndexSearcher(wrong).count(query) == 6,
                    "different counts");
            // No third-page record exists for this independent session. An existing
            // successor must not be the only thing protecting us from a swapped index.
            UUID id = UUID.fromString(Files.readString(work.resolve("other-client")));
            var second = new SavedPages.Handle(id, 2);
            var third = new SavedPages.Handle(id, 3);
            check(!Files.exists(pages.ticket(third)), "already served");
            refused("wrong commit", () -> pages.resume(second, SHOP));
            check(!Files.exists(pages.ticket(third)), "published from wrong index");
            refused("wrong commit", () -> pages.resume(h, SHOP));
            System.out.println("RESTART missing=refused sameGeneration=" + segments
                    + " sameCount=6 differentCommit=refused noSuccessor=true");
        }
        Files.move(saved, work.resolve("wrong"));
        Files.move(away, saved);
    }

    void finish() throws Exception {
        clock.set(END - 1);
        var h = handle(2);
        var replay = pages.resume(h, SHOP);
        expect(replay, true, "[C@200, D@200]");
        check(replay.next().equals(handle(3)), "lost response changed handle");
        var last = pages.resume(replay.next(), SHOP);
        String tail = expect(last, false, "[E@200, F@400]");
        check(!Files.exists(pages.ticket(handle(4))), "extra page");
        System.out.println("RESTART lostReply=secondReplayed last=" + tail + " hasNext=false");
        for (var changed : List.of(
                new SavedPages.Scope("other", 7, "scanner", "tools", 2),
                new SavedPages.Scope("buyer", 8, "scanner", "tools", 2),
                new SavedPages.Scope("buyer", 7, "shelf", "tools", 2),
                new SavedPages.Scope("buyer", 7, "scanner", "books", 2),
                new SavedPages.Scope("buyer", 7, "scanner", "tools", 3)))
            refused("request changed", () -> pages.resume(h, changed));

        var ticket = pages.ticket(h);
        byte[] good = Files.readAllBytes(ticket);
        var successor = pages.ticket(handle(3));
        byte[] originalNext = Files.readAllBytes(successor);
        Files.write(successor, good);
        refused("different page boundary", () -> pages.resume(h, SHOP));
        check(java.util.Arrays.equals(good, Files.readAllBytes(successor)), "overwrote conflicting cursor");
        Files.write(successor, originalNext);
        Files.write(ticket, Files.readAllBytes(pages.ticket(handle(3))));
        refused("wrong cursor", () -> pages.resume(h, SHOP));
        byte[] damaged = good.clone();
        damaged[damaged.length - 5] ^= 1;
        Files.write(ticket, damaged);
        refused("damaged cursor", () -> pages.resume(h, SHOP));
        Files.write(ticket, new byte[]{0});
        refused("incomplete cursor", () -> pages.resume(h, SHOP));
        Files.write(ticket, good);
        checkIdentity(h);
        expect(pages.resume(h, SHOP), true, "[C@200, D@200]");
        var ticks = new AtomicLong(END - 1);
        var slow = new SavedPages(work, ticks::getAndIncrement);
        refused("expired", () -> slow.resume(h, SHOP));
        clock.set(END);
        refused("expired", () -> pages.resume(h, SHOP));
        refused("expired", () -> pages.resume(handle(3), SHOP));
        System.out.println("RESTART changedScope=5 wrongPage=refused damaged=refused writeConflict=kept expiresDuringRead=refused expiredAt60s=both");
    }

    public static void main(String[] args) throws Exception {
        var test = new VerifyRestart(Path.of(args[1]));
        switch (args[0]) {
            case "prepare" -> test.prepare();
            case "resume" -> test.resume();
            case "finish" -> test.finish();
            default -> throw new IllegalArgumentException(args[0]);
        }
    }
}
