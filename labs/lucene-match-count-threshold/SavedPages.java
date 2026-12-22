import java.io.*;
import java.nio.ByteBuffer;
import java.nio.file.*;
import java.util.Arrays;
import java.util.HexFormat;
import java.util.List;
import java.util.UUID;
import java.util.function.LongSupplier;
import java.util.zip.CRC32C;
import org.apache.lucene.index.*;
import org.apache.lucene.search.FieldDoc;
import org.apache.lucene.search.IndexSearcher;
import org.apache.lucene.store.FSDirectory;
import org.apache.lucene.store.IOContext;
import org.apache.lucene.util.BytesRef;

/** Private service-owned local storage. One immutable index copy can serve many sessions. */
final class SavedPages {
    // Change the contract if query, schema, sort or cursor interpretation changes.
    private static final String FORMAT = "catalog/v1/token+category/cents+sku";
    record Scope(String user, long permissionVersion, String token, String category, int size) {
        Scope {
            if (size < 1 || size > 100) throw new IllegalArgumentException("page size");
        }
    }
    record View(UUID folder, String commit) {}
    record Handle(UUID session, int page) {}
    record Page(List<SearchPages.Item> items, Handle next) {}
    private record Boundary(View view, Scope scope, long deadline, FieldDoc last) {}

    private final Path root;
    private final LongSupplier millis;

    SavedPages(Path privateDirectory, LongSupplier epochMillis) {
        root = privateDirectory;
        millis = epochMillis;
    }

    private static String identity(IndexCommit commit) throws IOException {
        var info = SegmentInfos.readCommit(commit.getDirectory(), commit.getSegmentsFileName());
        return HexFormat.of().formatHex(info.getId());
    }

    // Caller holds SnapshotDeletionPolicy.snapshot() through the copy and releases in finally.
    View publish(IndexCommit pinned) throws IOException {
        var view = new View(UUID.randomUUID(), identity(pinned));
        Path staged = Files.createTempDirectory(root, ".copy-");
        try (var target = FSDirectory.open(staged)) {
            for (String name : pinned.getFileNames())
                target.copyFrom(pinned.getDirectory(), name, name, IOContext.DEFAULT);
            target.sync(pinned.getFileNames());
            target.syncMetaData();
            try (var reader = DirectoryReader.open(target)) {
                checkView(view, reader);
                for (var leaf : reader.leaves()) leaf.reader().checkIntegrity();
            }
        }
        Files.move(staged, folder(view), StandardCopyOption.ATOMIC_MOVE);
        return view;
    }

    private static void checkView(View expected, DirectoryReader reader) throws IOException {
        if (!identity(reader.getIndexCommit()).equals(expected.commit()))
            throw new IOException("wrong commit");
    }

    Path folder(View view) { return root.resolve("view-" + view.folder()); }
    Path ticket(Handle handle) { return root.resolve(handle.session() + "-" + handle.page() + ".page"); }

    Page first(View view, Scope scope, long deadline) throws IOException {
        return read(new Handle(UUID.randomUUID(), 1), new Boundary(view, scope, deadline, null));
    }

    Page resume(Handle handle, Scope authorizedNow) throws IOException {
        var state = decode(handle, Files.readAllBytes(ticket(handle)));
        if (!state.scope().equals(authorizedNow)) throw new IOException("request changed");
        return read(handle, state);
    }

    private void valid(long deadline) throws IOException {
        if (millis.getAsLong() >= deadline) throw new IOException("expired");
    }

    private Page read(Handle handle, Boundary state) throws IOException {
        valid(state.deadline());
        var scope = state.scope();
        Path path = folder(state.view());
        if (!Files.isDirectory(path)) throw new IOException("missing snapshot");
        try (var dir = FSDirectory.open(path); var reader = DirectoryReader.open(dir)) {
            checkView(state.view(), reader);
            var result = SearchPages.slice(new IndexSearcher(reader),
                    SearchPages.query(scope.token(), scope.category()), scope.size(), state.last());
            Handle next = null;
            if (result.next() != null) {
                next = new Handle(handle.session(), Math.incrementExact(handle.page()));
                save(next, new Boundary(state.view(), scope, state.deadline(), result.next()));
            }
            valid(state.deadline());
            return new Page(result.items(), next);
        }
    }

    // Publish complete bytes before returning a handle. Parallel retries must agree.
    private void save(Handle handle, Boundary state) throws IOException {
        byte[] bytes = encode(handle, state);
        Path destination = ticket(handle);
        Path staging = Files.createTempFile(root, ".page-", ".tmp");
        try {
            Files.write(staging, bytes);
            try {
                Files.createLink(destination, staging);
            } catch (FileAlreadyExistsException race) {
                if (!Arrays.equals(bytes, Files.readAllBytes(destination)))
                    throw new IOException("different page boundary", race);
            }
        } finally {
            Files.deleteIfExists(staging);
        }
    }

    // Only this sort: long cents and the UTF-8 SKU. Score is not part of it.
    private static byte[] encode(Handle handle, Boundary b) throws IOException {
        var data = new ByteArrayOutputStream();
        try (var out = new DataOutputStream(data)) {
            out.writeUTF(FORMAT);
            out.writeUTF(handle.session().toString());
            out.writeInt(handle.page());
            out.writeUTF(b.view().folder().toString());
            out.writeUTF(b.view().commit());
            out.writeUTF(b.scope().user());
            out.writeLong(b.scope().permissionVersion());
            out.writeUTF(b.scope().token());
            out.writeUTF(b.scope().category());
            out.writeInt(b.scope().size());
            out.writeLong(b.deadline());
            out.writeInt(b.last().doc);
            out.writeLong((Long) b.last().fields[0]);
            out.writeUTF(((BytesRef) b.last().fields[1]).utf8ToString());
            var crc = new CRC32C();
            crc.update(data.toByteArray());
            out.writeInt((int) crc.getValue());
        }
        return data.toByteArray();
    }

    private static Boundary decode(Handle handle, byte[] bytes) throws IOException {
        int n = bytes.length - Integer.BYTES;
        if (n <= 0) throw new IOException("incomplete cursor");
        var crc = new CRC32C();
        crc.update(bytes, 0, n);
        if ((int) crc.getValue() != ByteBuffer.wrap(bytes, n, Integer.BYTES).getInt())
            throw new IOException("damaged cursor");
        try (var in = new DataInputStream(new ByteArrayInputStream(bytes, 0, n))) {
            if (!FORMAT.equals(in.readUTF()) || !handle.session().toString().equals(in.readUTF())
                    || handle.page() != in.readInt()) throw new IOException("wrong cursor");
            var view = new View(UUID.fromString(in.readUTF()), in.readUTF());
            var scope = new Scope(in.readUTF(), in.readLong(), in.readUTF(), in.readUTF(), in.readInt());
            long deadline = in.readLong();
            var last = new FieldDoc(in.readInt(), Float.NaN, new Object[]{in.readLong(), new BytesRef(in.readUTF())});
            if (in.read() != -1) throw new IOException("unexpected cursor data");
            return new Boundary(view, scope, deadline, last);
        }
    }
}
