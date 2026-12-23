import com.ibm.icu.util.VersionInfo;
import java.nio.file.Files;
import java.nio.file.Path;
import java.sql.Connection;
import java.sql.DriverManager;
import java.sql.SQLException;
import java.util.ArrayList;
import java.util.List;
import java.util.UUID;
import java.util.concurrent.CyclicBarrier;
import java.util.concurrent.Executors;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicLong;

class VerifySnapshot {
    static final Snapshot.Viewer ANN = new Snapshot.Viewer("north", "ann");
    static final Snapshot.Viewer BEN = new Snapshot.Viewer("north", "ben");
    static final Snapshot.Viewer SOUTH = new Snapshot.Viewer("south", "ann");
    static final String PINYIN = "zh-Hans-u-co-pinyin";
    static final String STROKE = "zh-Hans-u-co-stroke";

    static Verify.Warehouse w(String id, String name) { return new Verify.Warehouse(id, name); }

    static Snapshot.Directory original() {
        return new Snapshot.Directory("north", new Verify.Listing(PINYIN, 7, List.of(
            w("BJ2", "北京仓"), w("SH", "上海仓"), w("HZ", "杭州仓"),
            w("GZ", "广州仓"), w("BJ1", "北京仓"), w("AQ", "安庆仓"))));
    }

    static Snapshot.Directory changed() {
        return new Snapshot.Directory("north", new Verify.Listing(STROKE, 8, List.of(
            w("BJ2", "天津仓"), w("SH", "上海仓"), w("HZ", "杭州仓"),
            w("BJ1", "北京仓"), w("AQ", "安庆仓"))));
    }

    interface Action { void run() throws Exception; }

    static void reject(Action action) throws Exception {
        try {
            action.run();
            throw new AssertionError("old page accepted");
        } catch (Snapshot.Restart expected) {
            Verify.eq(expected.getMessage(), "CURSOR_RESTART");
        }
    }

    static int count(Connection db, String sql) throws SQLException {
        try (var st = db.createStatement(); var r = st.executeQuery(sql)) {
            r.next();
            return r.getInt(1);
        }
    }

    static void sizes(Connection db, int headers, int rows) throws SQLException {
        Verify.eq(count(db, "SELECT count(*) FROM listing"), headers);
        Verify.eq(count(db, "SELECT count(*) FROM listing_row"), rows);
    }

    static void seed(Connection db, Snapshot store, Path cursorFile) throws Exception {
        Snapshot.schema(db);
        try (var st = db.createStatement()) {
            st.executeUpdate("""
                INSERT INTO access_state VALUES
                  ('north','ann',1,TRUE), ('north','ben',1,TRUE), ('south','ann',1,TRUE)
                """);
        }
        var p = store.start(ANN, original(), 1000);
        Verify.eq(Verify.ids(p.rows()), List.of("AQ", "BJ1"));
        Verify.eq(p.next().after(), 2);
        sizes(db, 1, 6);
        // Simulate the listing service retaining a trusted position between JVMs.
        Files.writeString(cursorFile, p.next().snapshot() + " " + p.next().after());
        System.out.println("CHECK first=" + Verify.ids(p.rows()) + " persisted=6");
    }

    static void rollback(Connection db, Snapshot store) throws Exception {
        var rows = new ArrayList<>(changed().listing().catalog);
        rows.add(w("SH", "杭州分仓"));
        try {
            store.start(ANN, new Snapshot.Directory("north", new Verify.Listing(STROKE, 8, rows)), 2000);
            throw new AssertionError("duplicate ID accepted");
        } catch (SQLException e) {
            Verify.eq(e.getSQLState(), "23505");
        }
        sizes(db, 1, 6);
        System.out.println("CHECK duplicate_id=23505 rollback=headers:1,rows:6");
    }

    static void replay(Snapshot store, Snapshot.Cursor old) throws Exception {
        var gate = new CyclicBarrier(2);
        try (var pool = Executors.newFixedThreadPool(2)) {
            java.util.concurrent.Callable<Snapshot.Page> request = () -> {
                gate.await(5, TimeUnit.SECONDS);
                return store.resume(ANN, old);
            };
            var a = pool.submit(request);
            var b = pool.submit(request);
            var second = a.get(10, TimeUnit.SECONDS);
            Verify.eq(second, b.get(10, TimeUnit.SECONDS));
            Verify.eq(second.scope(), original().listing().scope);
            Verify.eq(second.rows(), List.of(w("BJ2", "北京仓"), w("GZ", "广州仓")));
            var last = store.resume(ANN, second.next());
            Verify.eq(last.rows(), List.of(w("HZ", "杭州仓"), w("SH", "上海仓")));
            Verify.eq(last.next(), null);
            System.out.println("CHECK reopened=" + Verify.ids(second.rows()) + "/" +
                Verify.ids(last.rows()) + " old_name=" + second.rows().getFirst().name() + " replay=same");
        }
    }

    static void scope(Connection db, Snapshot store, Snapshot.Cursor old) throws Exception {
        reject(() -> store.resume(SOUTH, old));
        reject(() -> store.resume(BEN, old));
        reject(() -> store.start(SOUTH, changed(), 2000));
        reject(() -> store.resume(ANN, new Snapshot.Cursor(old.snapshot(), 3)));
        var saved = store.start(BEN, changed(), 2000).next();
        db.setAutoCommit(false);
        try (var st = db.createStatement()) {
            Verify.eq(st.executeUpdate("""
                UPDATE access_state SET epoch=epoch+1, allowed=FALSE
                WHERE tenant='north' AND actor='ben'
                """), 1);
            blockedUntilCommit(db, () -> store.resume(BEN, saved), () -> {});
            reject(() -> store.start(BEN, changed(), 2000));
            Verify.eq(st.executeUpdate("""
                UPDATE access_state SET epoch=epoch+1, allowed=TRUE
                WHERE tenant='north' AND actor='ben'
                """), 1);
            db.commit();
            reject(() -> store.resume(BEN, saved));
        } finally {
            db.rollback();
            db.setAutoCommit(true);
        }
        var replacement = store.start(BEN, changed(), 2000).next();
        Verify.eq(saved.snapshot().equals(replacement.snapshot()), false);
        Verify.eq(store.resume(BEN, replacement).rows().size(), 2);
        System.out.println("CHECK tenant/actor/revoke/regrant=restart revoke_wait=true new_grant=fresh");
    }

    // Signal a real H2 lock wait before changing the clock or committing a revocation.
    static void blockedUntilCommit(Connection db, Action read, Runnable beforeCommit) throws Exception {
        try (var pool = Executors.newSingleThreadExecutor()) {
            var waiting = pool.submit(() -> {
                reject(read);
                return "restart";
            });
            try {
                long start = System.nanoTime();
                String waits = "SELECT COUNT(*) FROM INFORMATION_SCHEMA.SESSIONS WHERE BLOCKER_ID=SESSION_ID()";
                while (count(db, waits) == 0) {
                    if (waiting.isDone() || System.nanoTime() - start > TimeUnit.SECONDS.toNanos(4))
                        throw new AssertionError("authorization lock wait not observed");
                    Thread.sleep(5);
                }
                beforeCommit.run();
            } finally {
                db.commit();
            }
            Verify.eq(waiting.get(8, TimeUnit.SECONDS), "restart");
        }
    }

    static void expireWhileWaiting(Connection db, AtomicLong clock, Snapshot store,
                                   Snapshot.Cursor old) throws Exception {
        clock.set(1999);
        Verify.eq(Verify.ids(store.resume(ANN, old).rows()), List.of("BJ2", "GZ"));
        db.setAutoCommit(false);
        try (var st = db.createStatement()) {
            st.executeQuery("SELECT * FROM access_state WHERE actor='ann' AND tenant='north' FOR UPDATE").close();
            blockedUntilCommit(db, () -> store.resume(ANN, old), () -> clock.set(2000));
        } finally {
            db.setAutoCommit(true);
        }
        reject(() -> store.resume(ANN, old));
        System.out.println("CHECK before_deadline=read observed_lock_wait=true at_deadline=restart");
    }

    static void resume(Connection db, Snapshot store, Path cursorFile, AtomicLong clock) throws Exception {
        var parts = Files.readString(cursorFile).split(" ");
        var old = new Snapshot.Cursor(UUID.fromString(parts[0]), Integer.parseInt(parts[1]));
        rollback(db, store);
        var latest = changed();
        var fresh = store.start(ANN, latest, 2000);
        var rows = new ArrayList<>(fresh.rows());
        for (var c = fresh.next(); c != null;) {
            var page = store.resume(ANN, c);
            Verify.eq(page.scope(), latest.listing().scope);
            rows.addAll(page.rows());
            c = page.next();
        }
        Verify.eq(rows, latest.listing().after(null));
        Verify.eq(rows.contains(w("BJ2", "天津仓")), true);
        Verify.eq(Verify.ids(rows).contains("GZ"), false);
        System.out.println("CHECK new_stroke=" + Verify.ids(rows) + " renamed=BJ2 removed=GZ");
        replay(store, old);
        scope(db, store, old);
        sizes(db, 4, 21);
        expireWhileWaiting(db, clock, store, old);
        sizes(db, 4, 21);
        Verify.eq(store.purge(), 1);
        Verify.eq(store.purge(), 0);
        sizes(db, 3, 15);
        reject(() -> store.resume(ANN, old));
        Verify.eq(store.resume(ANN, fresh.next()).rows(), rows.subList(2, 4));
        try (var damage = db.prepareStatement("DELETE FROM listing_row WHERE sid=? AND pos=?")) {
            damage.setObject(1, fresh.next().snapshot());
            for (int missing : List.of(5, 3)) {
                damage.setInt(2, missing);
                Verify.eq(damage.executeUpdate(), 1);
                reject(() -> store.resume(ANN, new Snapshot.Cursor(fresh.next().snapshot(), missing - 1)));
            }
        }
        System.out.println("CHECK missing_last/middle=restart");
        clock.set(3000);
        Verify.eq(store.purge(), 3);
        sizes(db, 0, 0);
        System.out.println("CHECK purge=1/0 remaining=3:15 current=read final=0:0");
    }

    public static void main(String[] args) throws Exception {
        Path dir = Path.of(args[1]).toAbsolutePath();
        String url = "jdbc:h2:file:" + dir.resolve("warehouse") + ";LOCK_TIMEOUT=7000";
        var clock = new AtomicLong(1000);
        var store = new Snapshot(url, clock::get);
        Path cursor = dir.resolve("server-cursor");
        try (var db = DriverManager.getConnection(url)) {
            if ("first".equals(args[0])) {
                System.out.println("ICU " + VersionInfo.ICU_VERSION + " H2 " + db.getMetaData().getDatabaseProductVersion());
                seed(db, store, cursor);
            } else if ("resume".equals(args[0])) {
                resume(db, store, cursor, clock);
            } else {
                throw new IllegalArgumentException("unknown phase");
            }
        }
    }
}
