import java.io.DataInputStream;
import java.io.DataOutputStream;
import java.nio.file.Files;
import java.nio.file.Path;
import java.sql.Connection;
import java.sql.DriverManager;
import java.util.Arrays;
import java.util.Set;
import java.util.concurrent.TimeUnit;

class VerifyInbox {
    static final long MINUTE = VerifyThreshold.MINUTE;
    static final Set<String> ROSTER = VerifyThreshold.ROSTER;
    static final ShipmentInbox MAIN = new ShipmentInbox("carrier", MINUTE);
    static final ShipmentInbox NEXT = new ShipmentInbox("carrier", MINUTE + 1);
    static final ShipmentInbox OTHER = new ShipmentInbox("other", MINUTE);

    static void check(boolean ok, String label) {
        if (!ok) throw new AssertionError(label);
    }

    static Connection open() throws Exception {
        int port = Integer.parseInt(System.getenv("INBOX_PORT"));
        var db = DriverManager.getConnection("jdbc:postgresql://127.0.0.1:" + port
                + "/postgres?sslmode=disable&connectTimeout=3&socketTimeout=15",
                "lab", System.getenv("INBOX_PASSWORD"));
        db.setAutoCommit(false);
        return db;
    }

    // A trusted sender retains the sealed bytes across receiver exits.
    static void save(String name, ShipmentWindow.Batch batch) throws Exception {
        try (var out = new DataOutputStream(Files.newOutputStream(Path.of(name)))) {
            out.writeLong(batch.minute());
            out.writeUTF(batch.source());
            out.writeLong(batch.within());
            out.write(batch.payload());
        }
    }

    static ShipmentWindow.Batch load(String name) throws Exception {
        try (var in = new DataInputStream(Files.newInputStream(Path.of(name)))) {
            long minute = in.readLong();
            String source = in.readUTF();
            long within = in.readLong();
            return ShipmentWindow.Batch.restore(minute, source, in.readAllBytes(), within);
        }
    }

    static void expect(Connection db, ShipmentInbox key, String status, long within, long total)
            throws Exception {
        var result = key.read(db);
        check(result.status().name().equals(status), key + " " + result);
        Verify.eq(result.within(), within);
        Verify.eq(result.total(), total);
        Verify.eq(result.p95Us(), total == 0 ? 0 : 250_111);
        Verify.eq(result.bucketEstimate(), total == 0 ? 0 : 95);
    }

    static void append(Connection db, ShipmentInbox key, String file, String expected) throws Exception {
        var got = key.append(db, load(file));
        check(got.name().equals(expected), key + " " + got + " expected " + expected);
    }

    static void register(Connection db) throws Exception {
        var west = VerifyThreshold.sampler("west-7");
        for (int i = 0; i < 93; i++) west.recordNanos(10_000_000);
        west.recordNanos(250_000_000);
        save("west", west.seal());
        save("east", VerifyThreshold.east(250_001_000));
        save("pass", VerifyThreshold.east(250_000_000));
        save("faster", VerifyThreshold.east(10_000_000));
        check(Arrays.equals(load("east").payload(), load("pass").payload()), "same bucket bytes");
        check(!Arrays.equals(load("pass").payload(), load("faster").payload()), "changed distribution");
        VerifyThreshold.rejects(() -> ShipmentWindow.Batch.restore(MINUTE, "east-4",
                load("east").payload(), 7));
        var meta = db.getMetaData();
        System.out.println("INBOX PostgreSQL " + meta.getDatabaseProductVersion()
                + " pgJDBC " + meta.getDriverVersion());
        try (var s = db.createStatement()) {
            s.execute(Files.readString(Path.of("inbox.sql")));
        }
        MAIN.register(db, ROSTER);
        NEXT.register(db, ROSTER);
        OTHER.register(db, ROSTER);
        db.commit();

        db.setAutoCommit(true);
        VerifyThreshold.rejects(() -> MAIN.append(db, load("west")));
        db.setAutoCommit(false);
        MAIN.register(db, ROSTER);
        VerifyThreshold.rejects(() -> MAIN.register(db, Set.of("west-7", "east-3")));
        VerifyThreshold.rejects(() -> NEXT.append(db, load("west")));
        VerifyThreshold.rejects(() -> MAIN.append(db, VerifyThreshold.sampler("east-3").seal()));
        var absent = new ShipmentInbox("unregistered", MINUTE);
        VerifyThreshold.rejects(() -> absent.append(db, load("east")));
        VerifyThreshold.rejects(() -> absent.read(db));
        db.rollback();
        expect(db, MAIN, "MISSING", 0, 0);
        System.out.println("INBOX rejected wrong roster, generation, minute and unregistered channel");
    }

    static void recover(Connection db) throws Exception {
        expect(db, MAIN, "MISSED", 94, 100);
        append(db, MAIN, "east", "DUPLICATE");
        append(db, MAIN, "west", "DUPLICATE");
        db.commit();
        expect(db, MAIN, "MISSED", 94, 100);
        System.out.println("INBOX exit after commit before reply -> DUPLICATE, MISSED 94/100");
        expect(db, OTHER, "MISSING", 0, 0);
        append(db, OTHER, "west", "STORED");
        append(db, OTHER, "pass", "STORED");
        for (String id : ROSTER) NEXT.append(db, new ShipmentWindow.Sampler(MINUTE + 1, id).seal());
        db.commit();
        expect(db, NEXT, "NO_TRAFFIC", 0, 0);
        expect(db, OTHER, "MET", 95, 100);
        append(db, OTHER, "faster", "CONFLICT");
        try (var reader = open()) {
            expect(reader, OTHER, "MET", 95, 100);
            expect(db, OTHER, "CONFLICT", 0, 0);
            db.rollback();
            expect(db, OTHER, "MET", 95, 100);
        }
        System.out.println("INBOX rolled-back conflict leaves other channel MET 95/100, next minute NO_TRAFFIC");
    }

    // Hold an uncommitted insert until a separate JVM is actually waiting in PostgreSQL.
    static void race(Connection db, String name, String peerFile, boolean rollback,
                     String expectedReceipt, String outcome) throws Exception {
        var key = new ShipmentInbox(name, MINUTE);
        key.register(db, ROSTER);
        append(db, key, "west", "STORED");
        db.commit();
        append(db, key, "east", "STORED");
        var child = new ProcessBuilder("java", "-Djava.awt.headless=true", "-cp",
                System.getProperty("java.class.path"), "VerifyInbox", "peer", name,
                peerFile, expectedReceipt).inheritIO().start();
        try {
            long end = System.nanoTime() + TimeUnit.SECONDS.toNanos(7);
            try (var s = db.createStatement()) {
                while (true) {
                    try (var blocked = s.executeQuery("""
                            SELECT EXISTS (SELECT 1 FROM pg_locks WHERE NOT granted
                               AND pg_backend_pid() = ANY(pg_blocking_pids(pid)))
                            """)) {
                        blocked.next();
                        if (blocked.getBoolean(1)) break;
                    }
                    check(child.isAlive() && System.nanoTime() < end, "no blocked insert");
                    Thread.sleep(15);
                }
            }
            try (var reader = open()) {
                expect(reader, key, "MISSING", 0, 0);
            }
            if (rollback) db.rollback(); else db.commit();
            check(child.waitFor(10, TimeUnit.SECONDS) && child.exitValue() == 0, "receiver failed");
        } finally {
            if (child.isAlive()) {
                child.destroyForcibly();
                child.waitFor();
            }
        }
        expect(db, key, outcome, outcome.equals("CONFLICT") ? 0 : 94,
                outcome.equals("CONFLICT") ? 0 : 100);
        System.out.println("INBOX " + name + " blocked, " + (rollback ? "rollback" : "commit")
                + " -> " + expectedReceipt + ", " + outcome);
    }

    static void restart(Connection db) throws Exception {
        var disputed = new ShipmentInbox("same-bucket", MINUTE);
        for (var key : new ShipmentInbox[]{disputed, OTHER}) {
            expect(db, key, "CONFLICT", 0, 0);
            append(db, key, "pass", "CONFLICT");
            append(db, key, "east", "CONFLICT");
            db.commit();
            expect(db, key, "CONFLICT", 0, 0);
        }
        try (var s = db.createStatement(); var row = s.executeQuery("""
                SELECT count(*), count(other_payload),
                  count(*) FILTER (WHERE channel='same-bucket' AND within_limit=0
                    AND other_within=1 AND payload=other_payload),
                  count(*) FILTER (WHERE channel='other' AND within_limit=1
                    AND other_within=1 AND payload<>other_payload)
                FROM shipment_report
                """)) {
            row.next();
            Verify.eq(row.getInt(1), 12);
            Verify.eq(row.getInt(2), 2);
            Verify.eq(row.getInt(3), 1);
            Verify.eq(row.getInt(4), 1);
        }
        expect(db, MAIN, "MISSED", 94, 100);
        expect(db, NEXT, "NO_TRAFFIC", 0, 0);
        System.out.println("INBOX restart: 12 source rows, 2 conflicts retained, original MISSED 94/100");
    }

    public static void main(String[] args) throws Exception {
        try (var db = open()) {
            switch (args[0]) {
                case "register" -> register(db);
                case "before" -> {
                    append(db, MAIN, "west", "STORED");
                    Runtime.getRuntime().halt(71);
                }
                case "retry" -> {
                    expect(db, MAIN, "MISSING", 0, 0);
                    append(db, MAIN, "west", "STORED");
                    db.commit();
                    expect(db, MAIN, "MISSING", 0, 0);
                    System.out.println("INBOX exit before commit -> STORED on retry, east MISSING");
                }
                case "after" -> {
                    append(db, MAIN, "east", "STORED");
                    db.commit();
                    Runtime.getRuntime().halt(72);
                }
                case "recover" -> recover(db);
                case "withdraw" -> {
                    append(db, OTHER, "faster", "CONFLICT");
                    db.commit();
                    Runtime.getRuntime().halt(73);
                }
                case "race" -> {
                    expect(db, OTHER, "CONFLICT", 0, 0);
                    System.out.println("INBOX commit conflict then exit -> MET withdrawn on reopen");
                    race(db, "identical", "east", false, "DUPLICATE", "MISSED");
                    race(db, "aborted", "east", true, "STORED", "MISSED");
                    race(db, "same-bucket", "pass", false, "CONFLICT", "CONFLICT");
                }
                case "peer" -> {
                    append(db, new ShipmentInbox(args[1], MINUTE), args[2], args[3]);
                    db.commit();
                }
                case "restart" -> restart(db);
                default -> throw new IllegalArgumentException(args[0]);
            }
        }
    }
}
