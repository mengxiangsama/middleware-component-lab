package io.github.middlewarelab.rocksdb;

import java.nio.ByteBuffer;
import java.nio.file.Path;
import org.junit.jupiter.api.BeforeAll;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;
import org.rocksdb.Options;
import org.rocksdb.RocksDB;
import org.rocksdb.RocksDBException;
import org.rocksdb.WriteBatch;
import org.rocksdb.WriteOptions;

import static java.nio.charset.StandardCharsets.UTF_8;
import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertTrue;

class ShipmentCheckpointTest {
    private static final byte[] SHIPPED_COUNT = "east:shipped".getBytes(UTF_8);
    private static final byte[] LAST_OFFSET = "partition-0:offset".getBytes(UTF_8);
    private static final Event FIRST = new Event(41, 3);
    private static final Event NEXT = new Event(42, 2);

    @TempDir
    Path directory;

    @BeforeAll
    static void loadNativeLibrary() {
        RocksDB.loadLibrary();
    }

    @Test
    void reopensAtTheBatchCheckpointAndSkipsReplay() throws RocksDBException {
        Path path = directory.resolve("atomic");

        try (var options = new Options().setCreateIfMissing(true);
             var database = RocksDB.open(options, path.toString());
             var writes = new WriteOptions().setSync(true)) {
            commit(database, writes, new State(2, 40));
            assertTrue(consume(database, writes, FIRST));
        }

        try (var options = new Options();
             var database = RocksDB.open(options, path.toString());
             var writes = new WriteOptions().setSync(true)) {
            assertEquals(new State(5, 41), read(database));
            assertFalse(consume(database, writes, FIRST));
            assertEquals(new State(5, 41), read(database));
            assertTrue(consume(database, writes, NEXT));
            assertEquals(new State(7, 42), read(database));
            System.out.println("Atomic batch: (count=5, offset=41) after reopen and replay; (7, 42) after next event");
        }
    }

    @Test
    void showsOvercountWhenOnlyTheFirstOfTwoWritesWasDone() throws RocksDBException {
        Path path = directory.resolve("separate");

        try (var options = new Options().setCreateIfMissing(true);
             var database = RocksDB.open(options, path.toString());
             var writes = new WriteOptions().setSync(true)) {
            commit(database, writes, new State(2, 40));
            database.put(writes, SHIPPED_COUNT, encode(2 + FIRST.quantity()));
        }

        try (var options = new Options();
             var database = RocksDB.open(options, path.toString());
             var writes = new WriteOptions().setSync(true)) {
            assertEquals(new State(5, 40), read(database));
            assertTrue(consume(database, writes, FIRST));
            assertEquals(new State(8, 41), read(database));
            System.out.println("Separate writes: (count=5, offset=40) after reopen; (8, 41) after replay");
        }
    }

    private static boolean consume(RocksDB database, WriteOptions writes, Event event) throws RocksDBException {
        State previous = read(database);
        if (event.offset() <= previous.offset()) {
            return false;
        }
        commit(database, writes, new State(previous.count() + event.quantity(), event.offset()));
        return true;
    }

    private static void commit(RocksDB database, WriteOptions writes, State state) throws RocksDBException {
        try (var batch = new WriteBatch()) {
            batch.put(SHIPPED_COUNT, encode(state.count()));
            batch.put(LAST_OFFSET, encode(state.offset()));
            database.write(writes, batch);
        }
    }

    private static State read(RocksDB database) throws RocksDBException {
        return new State(decode(database.get(SHIPPED_COUNT)), decode(database.get(LAST_OFFSET)));
    }

    private static byte[] encode(long value) {
        return ByteBuffer.allocate(Long.BYTES).putLong(value).array();
    }

    private static long decode(byte[] value) {
        return ByteBuffer.wrap(value).getLong();
    }

    private record State(long count, long offset) {}

    private record Event(long offset, long quantity) {}
}
