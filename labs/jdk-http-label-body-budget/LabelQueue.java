import java.io.IOException;
import java.net.URI;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.net.http.HttpResponse.BodySubscriber;
import java.nio.ByteBuffer;
import java.security.MessageDigest;
import java.security.NoSuchAlgorithmException;
import java.sql.*;
import java.time.Duration;
import java.util.*;
import java.util.concurrent.*;

/** One database, one current issue per parcel. No printer calls here. */
final class LabelQueue {
    static final int LIMIT = 4096;  // Small HTTP bodies without content encoding.
    enum Result { QUEUED, REPLAY, STALE, EMPTY, CLAIMED }
    enum Decision { GRANTED, TAKEN, STALE, EMPTY }
    record Ticket(String station, String request) {
        Ticket {
            if (station.isBlank() || request.isBlank())
                throw new IllegalArgumentException("missing claim identity");
        }
    }
    record Handoff(Decision decision, Ticket owner, byte[] payload) {}
    private record Entry(Ticket owner, byte[] payload) {}

    static final class ClaimInProgress extends SQLException {
        ClaimInProgress() { super("check the existing print job before reissuing"); }
    }

    // Trusted issuance data, independent of the download response.
    record Issue(String parcel, long revision, String carrier, String account,
                 String reference, String tracking, int size, String digest) {
        Issue {
            if (revision < 1 || size < 1 || size > LIMIT || !digest.matches("[0-9a-f]{64}"))
                throw new IllegalArgumentException("invalid label metadata");
            for (var id : List.of(parcel, carrier, account, reference, tracking))
                if (id.isBlank()) throw new IllegalArgumentException("empty identity");
        }
        boolean matches(byte[] bytes) {
            return bytes.length == size && sha256(bytes).equals(digest);
        }
    }

    static String sha256(byte[] bytes) {
        try {
            return HexFormat.of().formatHex(MessageDigest.getInstance("SHA-256").digest(bytes));
        } catch (NoSuchAlgorithmException e) {
            throw new IllegalStateException(e);
        }
    }

    static final class TooLarge extends IOException {}

    // Check each batch before the downstream subscriber buffers it, including chunked HTTP.
    static final class Limited implements BodySubscriber<byte[]> {
        private final BodySubscriber<byte[]> sink = HttpResponse.BodySubscribers.ofByteArray();
        private Flow.Subscription upstream;
        private int left = LIMIT;
        private boolean rejected;

        public CompletionStage<byte[]> getBody() { return sink.getBody(); }
        public void onSubscribe(Flow.Subscription s) { upstream = s; sink.onSubscribe(s); }
        public void onError(Throwable t) { if (!rejected) sink.onError(t); }
        public void onComplete() { if (!rejected) sink.onComplete(); }
        public void onNext(List<ByteBuffer> batch) {
            if (rejected) return;
            for (var b : batch) {
                if (b.remaining() > left) {
                    rejected = true;
                    upstream.cancel();
                    sink.onError(new TooLarge());
                    return;
                }
                left -= b.remaining();
            }
            sink.onNext(batch);
        }
    }

    private final String url;
    @FunctionalInterface
    interface ContentCheck {
        void verify(Issue issue, byte[] bytes) throws IOException;
    }

    private static final ContentCheck DIGEST_ONLY = (issue, bytes) -> {};
    private final ContentCheck contentCheck;

    // Original text-only contract relies on the independent issue digest.
    LabelQueue(String url) { this(url, DIGEST_ONLY); }

    LabelQueue(String url, ContentCheck contentCheck) {
        this.url = url;
        this.contentCheck = Objects.requireNonNull(contentCheck);
    }

    // Resolve endpoint from trusted configuration and the original issue, never a new order.
    Result fetch(HttpClient http, URI endpoint, Issue expected, Duration budget)
            throws IOException, InterruptedException, ExecutionException, TimeoutException, SQLException {
        long start = System.nanoTime();
        long nanos = budget.toNanos();
        if (nanos <= 0) throw new TimeoutException();
        var request = HttpRequest.newBuilder(endpoint).GET().build();
        var op = http.sendAsync(request, info -> new Limited());
        HttpResponse<byte[]> response;
        try {
            response = op.get(nanos - (System.nanoTime() - start), TimeUnit.NANOSECONDS);
            if (System.nanoTime() - start >= nanos) throw new TimeoutException();
        } catch (InterruptedException | TimeoutException e) {
            op.cancel(true);
            throw e;
        }
        if (response.statusCode() != 200 || !response.headers().allValues("Content-Encoding").isEmpty())
            throw new IOException("unexpected response");
        if (!expected.matches(response.body())) throw new IOException("label mismatch");
        contentCheck.verify(expected, response.body().clone()); // outside the issue lock
        return admit(expected, response.body());
    }

    void publish(Issue issue) throws SQLException {
        withIssue(issue.parcel(), (c, old) -> {
            replace(c, old, issue);
            return null;
        });
    }

    Result lookup(Issue issue) throws SQLException { return admit(issue, null); }

    private Result admit(Issue expected, byte[] body) throws SQLException {
        return withIssue(expected.parcel(), (c, current) -> {
            if (!expected.equals(current)) return Result.STALE;
            return checkOrInsert(c, current, body);
        });
    }

    // Only the first successful commit returns bytes. Replays return the recorded owner only.
    Handoff claim(Issue expected, Ticket ticket) throws SQLException {
        Objects.requireNonNull(ticket);
        if (contentCheck == DIGEST_ONLY) return grant(expected, ticket, null);

        // Do not trust pre-upgrade READY rows. Release the lock before rendering.
        record Preview(Handoff stopped, byte[] payload) {}
        Preview snapshot = withIssue(expected.parcel(), (c, current) -> {
            if (!expected.equals(current))
                return new Preview(new Handoff(Decision.STALE, null, null), null);
            Entry row = readEntry(c, current);
            if (row == null) return new Preview(new Handoff(Decision.EMPTY, null, null), null);
            if (row.owner() != null)
                return new Preview(new Handoff(Decision.TAKEN, row.owner(), null), null);
            return new Preview(null, row.payload());
        });
        if (snapshot.stopped() != null) return snapshot.stopped();
        try {
            contentCheck.verify(expected, snapshot.payload().clone());
        } catch (IOException invalid) {
            throw new SQLException("review stored label before handoff", invalid);
        }
        return grant(expected, ticket, snapshot.payload());
    }

    private Handoff grant(Issue expected, Ticket ticket, byte[] verified) throws SQLException {
        return withIssue(expected.parcel(), (c, current) -> {
            if (!expected.equals(current)) return new Handoff(Decision.STALE, null, null);
            Entry row = readEntry(c, current);
            if (row == null) return new Handoff(Decision.EMPTY, null, null);
            if (row.owner() != null) return new Handoff(Decision.TAKEN, row.owner(), null);
            if (verified != null && !Arrays.equals(verified, row.payload()))
                throw new SQLException("label changed during verification");
            try (var st = c.prepareStatement("""
                    UPDATE spool SET state='CLAIMED', station=?, request_id=?
                    WHERE parcel=? AND rev=? AND state='READY'
                    """)) {
                st.setString(1, ticket.station());
                st.setString(2, ticket.request());
                st.setString(3, current.parcel());
                st.setLong(4, current.revision());
                if (st.executeUpdate() != 1) throw new SQLException("claim conflict");
            }
            return new Handoff(Decision.GRANTED, ticket, row.payload());
        });
    }

    @FunctionalInterface
    private interface Locked<T> {
        T run(Connection c, Issue current) throws SQLException;
    }

    private <T> T withIssue(String parcel, Locked<T> operation) throws SQLException {
        try (var c = DriverManager.getConnection(url)) {
            c.setAutoCommit(false);
            try {
                T result = operation.run(c, lock(c, parcel));
                c.commit();
                return result;
            } catch (SQLException | RuntimeException error) {
                try { c.rollback(); } catch (SQLException e) { error.addSuppressed(e); }
                throw error;
            }
        }
    }

    private static Issue lock(Connection c, String parcel) throws SQLException {
        try (var st = c.prepareStatement("""
                SELECT rev, carrier, acct, issue_ref, tracking, byte_count, digest
                FROM current_issue WHERE parcel=? FOR UPDATE
                """)) {
            st.setString(1, parcel);
            try (var rs = st.executeQuery()) {
                if (!rs.next()) throw new SQLException("unknown parcel");
                return new Issue(parcel, rs.getLong(1), rs.getString(2), rs.getString(3),
                    rs.getString(4), rs.getString(5), rs.getInt(6), rs.getString(7));
            }
        }
    }

    // A parcel row was created at first issuance. Every replacement must use this same lock.
    private static void replace(Connection c, Issue old, Issue next) throws SQLException {
        if (old.equals(next)) return;
        if (next.revision() <= old.revision()) throw new SQLException("conflicting issue");
        // A worker may already hold the bytes. Invalidating the row cannot recall them.
        try (var held = c.prepareStatement("SELECT 1 FROM spool WHERE parcel=? AND state='CLAIMED'")) {
            held.setString(1, old.parcel());
            try (var rs = held.executeQuery()) {
                if (rs.next()) throw new ClaimInProgress();
            }
        }
        try (var cancel = c.prepareStatement(
                "UPDATE spool SET state='VOID' WHERE parcel=? AND state='READY'");
             var update = c.prepareStatement("""
                UPDATE current_issue SET rev=?,carrier=?,acct=?,issue_ref=?,tracking=?,
                    byte_count=?,digest=? WHERE parcel=?
                """)) {
            cancel.setString(1, old.parcel());
            cancel.executeUpdate();
            update.setLong(1, next.revision());
            update.setString(2, next.carrier());
            update.setString(3, next.account());
            update.setString(4, next.reference());
            update.setString(5, next.tracking());
            update.setInt(6, next.size());
            update.setString(7, next.digest());
            update.setString(8, next.parcel());
            if (update.executeUpdate() != 1) throw new SQLException("lost parcel");
        }
    }

    private static Entry readEntry(Connection c, Issue issue) throws SQLException {
        try (var read = c.prepareStatement("""
                SELECT state, payload, station, request_id FROM spool WHERE parcel=? AND rev=?
                """)) {
            read.setString(1, issue.parcel());
            read.setLong(2, issue.revision());
            try (var rs = read.executeQuery()) {
                if (!rs.next()) return null;
                byte[] stored = rs.getBytes(2);
                if (!issue.matches(stored)) throw new SQLException("queue conflict");
                return switch (rs.getString(1)) {
                    case "READY" -> new Entry(null, stored);
                    case "CLAIMED" -> new Entry(new Ticket(rs.getString(3), rs.getString(4)), stored);
                    default -> throw new SQLException("unexpected state for current issue");
                };
            }
        }
    }

    private static Result checkOrInsert(Connection c, Issue issue, byte[] bytes) throws SQLException {
        Entry row = readEntry(c, issue);
        if (row != null) {
            if (bytes != null && !Arrays.equals(bytes, row.payload())) throw new SQLException("queue conflict");
            return row.owner() == null ? Result.REPLAY : Result.CLAIMED;
        }
        if (bytes == null) return Result.EMPTY;
        try (var insert = c.prepareStatement(
                "INSERT INTO spool(parcel, rev, state, payload) VALUES(?, ?, 'READY', ?)")) {
            insert.setString(1, issue.parcel());
            insert.setLong(2, issue.revision());
            insert.setBytes(3, bytes);
            insert.executeUpdate();
            return Result.QUEUED;
        }
    }
}
