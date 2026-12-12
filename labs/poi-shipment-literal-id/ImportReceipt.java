import com.sun.net.httpserver.HttpServer;
import java.io.*;
import java.net.*;
import java.net.http.*;
import java.nio.charset.StandardCharsets;
import java.nio.file.*;
import java.security.MessageDigest;
import java.sql.*;
import java.time.Duration;
import java.util.*;
import java.util.concurrent.*;

import static java.nio.charset.StandardCharsets.UTF_8;

/** Real XLSX, HTTP loopback and MySQL. Synthetic authenticated scopes in the HTTP fixture, no real dispatch. */
class ImportReceipt {
    private static final int MAX_UPLOAD = 1024 * 1024;

    static class ChangedManifest extends SQLException {
        ChangedManifest() { super("request key is already bound to different rows"); }
    }

    record OrderLine(String order, String line) {}

    // Test gates only: pause the original upload after both writes, before commit.
    record CommitGate(boolean rollsBack, CountDownLatch staged, CountDownLatch release) {
        CommitGate(boolean rollsBack) { this(rollsBack,new CountDownLatch(1),new CountDownLatch(1)); }
        void arrive() throws Exception {
            staged.countDown();
            if (!release.await(12,TimeUnit.SECONDS)) throw new SQLException("commit gate exceeded");
            if (rollsBack) throw new FixtureRollback();
        }
    }
    static final class FixtureRollback extends SQLException {}

    static List<ImportMysql.Shipment> manifest(Path workbook) throws Exception {
        var rows = new ArrayList<>(ImportMysql.read(workbook, ImportMysql.Template.STANDARD));
        var ids = new HashSet<OrderLine>();
        for (var row : rows) {
            if (!ids.add(new OrderLine(row.order(), row.line())))
                throw new IllegalArgumentException("duplicate order line in workbook");
        }
        rows.sort(Comparator.comparing(ImportMysql.Shipment::order)
                            .thenComparing(ImportMysql.Shipment::line));
        return rows;
    }

    static byte[] identity(List<ImportMysql.Shipment> rows) throws Exception {
        // The existing parser checks every field against an ASCII allowlist
        // that excludes NUL. Version + fixed 3-field row format is unambiguous.
        var hash = MessageDigest.getInstance("SHA-256");
        hash.update("shipment-import/v1\0".getBytes(StandardCharsets.US_ASCII));
        for (var row : rows) {
            for (var field : List.of(row.order(), row.line(), row.tracking())) {
                hash.update(field.getBytes(StandardCharsets.US_ASCII));
                hash.update((byte) 0);
            }
        }
        return hash.digest();
    }

    @FunctionalInterface
    interface BeforeCommit { void run() throws Exception; }

    private static boolean validReference(String value) {
        return value!=null && ImportMysql.REFERENCE.matcher(value).matches();
    }

    static ImportMysql.Result submit(String supplier, String key, Path workbook) throws Exception {
        return submit(supplier,key,workbook,()->{});
    }

    static ImportMysql.Result submit(String supplier, String key, Path workbook,
                                    BeforeCommit beforeCommit) throws Exception {
        if (!validReference(supplier) || !validReference(key))
            throw new IllegalArgumentException("invalid supplier or request key");

        var rows = manifest(workbook);
        byte[] digest = identity(rows);
        try (var db = ImportMysql.connect("import_lab")) {
            db.setAutoCommit(false);
            try {
                boolean first = true;
                try (var insert = db.prepareStatement("""
                    INSERT INTO import_receipt (supplier,request_key,manifest_hash) VALUES (?,?,?)
                    """)) {
                    insert.setString(1,supplier); insert.setString(2,key); insert.setBytes(3,digest);
                    try { ImportMysql.check(insert.executeUpdate()==1, "claim receipt"); }
                    catch (SQLException e) {
                        // Only PK(supplier,request_key) is unique on this table.
                        if (e.getErrorCode()!=1062) throw e;
                        first = false;
                    }
                }
                if (!first) {
                    try (var get = db.prepareStatement("""
                        SELECT manifest_hash,new_rows,existing_rows FROM import_receipt
                        WHERE supplier=? AND request_key=? FOR SHARE
                        """)) {
                        get.setString(1,supplier); get.setString(2,key);
                        try (var prior = get.executeQuery()) {
                            if (!prior.next()) throw new SQLException("missing conflicting receipt");
                            if (!MessageDigest.isEqual(digest, prior.getBytes(1))) throw new ChangedManifest();
                            int newRows = prior.getInt(2);
                            if (prior.wasNull()) throw new SQLException("incomplete receipt");
                            int existing = prior.getInt(3);
                            if (prior.wasNull()) throw new SQLException("incomplete receipt");
                            db.commit();
                            return new ImportMysql.Result(newRows, existing);
                        }
                    }
                }
                var result = ImportMysql.writeRows(db,supplier,rows);
                try (var finish = db.prepareStatement("""
                    UPDATE import_receipt SET new_rows=?,existing_rows=?
                    WHERE supplier=? AND request_key=?
                    """)) {
                    finish.setInt(1,result.inserted()); finish.setInt(2,result.replayed());
                    finish.setString(3,supplier); finish.setString(4,key);
                    ImportMysql.check(finish.executeUpdate()==1, "finish receipt");
                }
                beforeCommit.run();
                db.commit();
                return result;
            } catch (Exception failure) {
                ImportMysql.rollback(db,failure);
                throw failure;
            }
        }
    }

    private static Optional<ImportMysql.Result> lookup(String supplier,String key) throws SQLException {
        if (!validReference(supplier) || !validReference(key)) return Optional.empty();
        // Fresh autocommit read from the writer, scoped to the authenticated supplier.
        // No FOR UPDATE / FOR SHARE, no fallback to a lookup by key only.
        try (var db=ImportMysql.connect("import_lab")) {
            db.setReadOnly(true);
            try (var get=db.prepareStatement("""
                SELECT new_rows,existing_rows FROM import_receipt
                WHERE supplier=? AND request_key=? AND new_rows IS NOT NULL AND existing_rows IS NOT NULL
                """)) {
                get.setString(1,supplier); get.setString(2,key);
                try (var row=get.executeQuery()) {
                    return row.next() ? Optional.of(new ImportMysql.Result(row.getInt(1),row.getInt(2)))
                                      : Optional.empty();
                }
            }
        }
    }

    private static String counts(ImportMysql.Result r) {
        return "inserted="+r.inserted()+" existing="+r.replayed();
    }

    private static void respond(com.sun.net.httpserver.HttpExchange e,int status,String body) throws IOException {
        e.getResponseHeaders().set("Cache-Control","no-store");
        e.getResponseHeaders().set("Content-Type","text/plain; charset=UTF-8");
        byte[] response=body.getBytes(UTF_8);
        e.sendResponseHeaders(status,response.length);
        e.getResponseBody().write(response);
    }

    private static HttpRequest upload(URI uri,String auth,String key,Path book) throws IOException {
        return HttpRequest.newBuilder(uri).timeout(Duration.ofSeconds(16))
              .header("Authorization",auth).header("Idempotency-Key",key)
              .POST(HttpRequest.BodyPublishers.ofFile(book)).build();
    }

    private static HttpResponse<String> post(HttpClient client,URI uri,String auth,String key,Path book)
            throws Exception {
        return client.send(upload(uri,auth,key,book),HttpResponse.BodyHandlers.ofString());
    }

    private static HttpResponse<String> get(HttpClient client,String address,String auth,String key)
            throws Exception {
        var builder=HttpRequest.newBuilder(URI.create(address+"/receipt/"+key)).timeout(Duration.ofSeconds(4));
        if (auth!=null) builder.header("Authorization",auth);
        return client.send(builder.GET().build(),HttpResponse.BodyHandlers.ofString());
    }

    private static void assertResponse(HttpResponse<String> response, int status, String body) {
        ImportMysql.check(response.statusCode()==status && response.body().equals(body),response);
    }

    private static int receiptCount() throws SQLException {
        try (var db=ImportMysql.connect("import_lab"); var s=db.createStatement();
             var result=s.executeQuery("SELECT count(*) FROM import_receipt")) {
            ImportMysql.check(result.next(),"receipt count"); return result.getInt(1);
        }
    }

    private static void requireReceiptLockWait(CompletableFuture<?> contender) throws Exception {
        try (var db=ImportMysql.connect("import_lab"); var stmt=db.createStatement()) {
            long deadline=System.nanoTime()+TimeUnit.SECONDS.toNanos(5);
            while (!contender.isDone() && System.nanoTime()<deadline) {
                try (var r=stmt.executeQuery("""
                    SELECT 1 FROM performance_schema.data_lock_waits w
                    JOIN performance_schema.data_locks l ON l.ENGINE_LOCK_ID=w.REQUESTING_ENGINE_LOCK_ID
                    WHERE l.OBJECT_SCHEMA='import_lab' AND l.OBJECT_NAME='import_receipt'
                      AND l.INDEX_NAME='PRIMARY' AND l.LOCK_TYPE='RECORD' LIMIT 1
                    """)) {
                    if (r.next()) return;
                }
                Thread.sleep(25);
            }
        }
        throw new AssertionError("expected an actual InnoDB receipt primary-key wait");
    }

    private static void race(HttpClient client,String address,String auth,String supplier,String key,
                             CommitGate gate,Path firstBook,Path secondBook,int secondStatus,String secondBody,
                             List<ImportMysql.Stored> expectedRows) throws Exception {
        int prior=receiptCount();
        var answer=HttpResponse.BodyHandlers.ofString();
        var owner=client.sendAsync(upload(URI.create(address+"/gate"),auth,key,firstBook),answer);
        CompletableFuture<HttpResponse<String>> contender;
        try {
            ImportMysql.check(gate.staged().await(9,TimeUnit.SECONDS),"original upload did not stage");
            contender=client.sendAsync(upload(URI.create(address+"/import"),auth,key,secondBook),answer);
            requireReceiptLockWait(contender);
            assertResponse(get(client,address,auth,key),404,"no-committed-receipt");
            ImportMysql.check(receiptCount()==prior && ImportMysql.readBack().stream()
                        .noneMatch(row->supplier.equals(row.supplier())),"staged upload must be invisible");
        } finally {
            gate.release().countDown();
        }

        if (gate.rollsBack()) assertResponse(owner.get(8,TimeUnit.SECONDS),503,"fixture-rolled-back");
        else assertResponse(owner.get(8,TimeUnit.SECONDS),200,"inserted=2 existing=0");
        assertResponse(contender.get(8,TimeUnit.SECONDS),secondStatus,secondBody);
        String expectedReceipt=gate.rollsBack() ? secondBody : "inserted=2 existing=0";
        assertResponse(get(client,address,auth,key),200,"registered "+expectedReceipt);
        ImportMysql.check(receiptCount()==prior+1 && ImportMysql.readBack().stream()
                    .filter(row->supplier.equals(row.supplier())).toList().equals(expectedRows),"one batch only");
    }

    public static void main(String[] args) throws Exception {
        Path dir=Path.of(args[0]);
        try (var db=ImportMysql.connect(""); var s=db.createStatement()) {
            s.execute("CREATE DATABASE import_lab");
            s.execute("USE import_lab");
            s.execute("""
                CREATE TABLE shipment_import (
                    supplier VARCHAR(64) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
                    order_ref VARCHAR(64) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
                    line_ref VARCHAR(64) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
                    tracking_ref VARCHAR(64) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
                    PRIMARY KEY(supplier,order_ref,line_ref)
                ) ENGINE=InnoDB
                """);
            s.execute("""
                CREATE TABLE import_receipt (
                    supplier VARCHAR(64) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
                    request_key VARCHAR(64) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
                    manifest_hash BINARY(32) NOT NULL,
                    new_rows INT NULL,
                    existing_rows INT NULL,
                    PRIMARY KEY(supplier,request_key),
                    CHECK ((new_rows IS NULL AND existing_rows IS NULL) OR
                      (new_rows IS NOT NULL AND existing_rows IS NOT NULL AND new_rows>=0 AND existing_rows>=0))
                ) ENGINE=InnoDB
                """);
        }
        var one = new ImportMysql.Shipment(ImportMysql.ORDER, ImportMysql.ORDER+"-1","000042");
        var two = new ImportMysql.Shipment(ImportMysql.ORDER, ImportMysql.ORDER+"-2","000043");
        var changedOne = new ImportMysql.Shipment(one.order(),one.line(),"42");
        var extra = new ImportMysql.Shipment("10","10-1","000044");
        var original = ImportMysql.fixture(dir,"receipt-original.xlsx","",one,two);
        var reordered = ImportMysql.fixture(dir,"receipt-reordered.xlsx","",two,one);
        var changed = ImportMysql.fixture(dir,"receipt-changed.xlsx","",extra,changedOne);
        var cleanThird = ImportMysql.fixture(dir,"receipt-fixed.xlsx","",extra,one);
        var duplicate = ImportMysql.fixture(dir,"receipt-duplicate.xlsx","",one,one);
        var separate = ImportMysql.fixture(dir,"receipt-supplier-b.xlsx","",one);
        ImportMysql.check(Files.mismatch(original,reordered)>=0,"test must use different file bytes");

        var dropped = new java.util.concurrent.atomic.AtomicInteger();
        var postCalls = new java.util.concurrent.atomic.AtomicInteger();
        var staged = new CountDownLatch(1);
        var releaseCommit = new CountDownLatch(1);
        String authA="Bearer "+UUID.randomUUID(), authB="Bearer "+UUID.randomUUID();
        // Synthetic tokens represent two pre-authenticated scopes, never a query parameter.
        String sameAuth="Bearer "+UUID.randomUUID(), diffAuth="Bearer "+UUID.randomUUID(),
               abortAuth="Bearer "+UUID.randomUUID();
        Map<String,String> scopes=Map.of(authA,"supplier-a",authB,"supplier-b",
            sameAuth,"supplier-race-same",diffAuth,"supplier-race-different",abortAuth,"supplier-race-abort");
        var same=new CommitGate(false);
        var different=new CommitGate(false);
        var abort=new CommitGate(true);
        Map<String,CommitGate> gates=Map.of("race-same",same,"race-different",different,"race-abort",abort);
        var workers=Executors.newVirtualThreadPerTaskExecutor();
        var http = HttpServer.create(new InetSocketAddress("127.0.0.1",0),0);
        http.setExecutor(workers);
        http.createContext("/", e -> {
            try (e) {
                var route=e.getRequestURI().getPath();
                boolean receipt=route.startsWith("/receipt/");
                boolean ingest=Set.of("/import","/lose-response","/gate").contains(route);
                if (!receipt && !ingest) { respond(e,404,"not-found"); return; }
                if (!(receipt ? "GET" : "POST").equals(e.getRequestMethod())) {
                    e.getResponseHeaders().set("Allow",receipt ? "GET" : "POST");
                    respond(e,405,"method-not-allowed"); return;
                }
                var token=e.getRequestHeaders().getFirst("Authorization");
                var supplier=token==null ? null : scopes.get(token);
                if (supplier==null) { respond(e,401,"authentication-required"); return; }
                if (receipt) {
                    if (e.getRequestURI().getRawQuery()!=null) {
                        respond(e,400,"receipt-accepts-request-id-only"); return;
                    }
                    try {
                        var result=lookup(supplier,route.substring("/receipt/".length()));
                        if (result.isPresent()) respond(e,200,"registered "+counts(result.get()));
                        else respond(e,404,"no-committed-receipt");
                    } catch (SQLException failed) {
                        // Database unavailable is not the same as no committed receipt.
                        respond(e,503,"lookup-unavailable");
                    }
                    return;
                }
                postCalls.incrementAndGet();
                byte[] bytes=e.getRequestBody().readNBytes(MAX_UPLOAD+1);
                if (bytes.length>MAX_UPLOAD) { respond(e,413,"workbook-too-large"); return; }
                Path temp=Files.createTempFile(dir,"import-body-",".xlsx");
                int status=200;
                String body;
                try {
                    Files.write(temp,bytes);
                    var key=e.getRequestHeaders().getFirst("Idempotency-Key");
                    var r=submit(supplier,key,temp,()->{
                        if ("/gate".equals(route)) {
                            var gate=gates.get(key);
                            if (gate==null) throw new SQLException("unknown fixture gate");
                            gate.arrive();
                        }
                        if ("/lose-response".equals(route)) {
                            staged.countDown();
                            if (!releaseCommit.await(12,TimeUnit.SECONDS))
                                throw new SQLException("commit gate exceeded");
                        }
                    });
                    if ("/lose-response".equals(route)) {
                        dropped.incrementAndGet();
                        // Close without HTTP status or response bytes after committing.
                        return;
                    }
                    body=counts(r);
                } catch (FixtureRollback c) { status=503; body="fixture-rolled-back"; }
                  catch (ChangedManifest c) { status=409; body="changed-manifest"; }
                  catch (ImportMysql.TrackingConflict c) { status=409; body="tracking-conflict"; }
                  catch (IllegalArgumentException | ImportMysql.InvalidCell c) { status=422; body="invalid-manifest"; }
                  catch (Exception c) {
                      c.printStackTrace();
                      status=500; body="fixture-failure";
                  } finally {
                    Files.deleteIfExists(temp);
                }
                respond(e,status,body);
            }
        });
        http.start();
        String address="http://127.0.0.1:"+http.getAddress().getPort();
        try (var client=HttpClient.newBuilder().connectTimeout(Duration.ofSeconds(3))
                                    .proxy(ProxySelector.of(null)).build()) {
            var good=URI.create(address+"/import");
            Path heldUpload=Files.copy(original,dir.resolve("only-first-upload.xlsx"));
            var inFlight=client.sendAsync(upload(URI.create(address+"/lose-response"),authA,"batch-17",heldUpload),
                                          HttpResponse.BodyHandlers.ofString());
            ImportMysql.check(staged.await(9,TimeUnit.SECONDS),"POST did not stage its rows and receipt");
            try {
                var invisible=get(client,address,authA,"batch-17");
                assertResponse(invisible,404,"no-committed-receipt");
                ImportMysql.check(invisible.headers().firstValue("Cache-Control").orElse("").equals("no-store"),
                                  "pending miss must not stick in a cache");
                ImportMysql.check(receiptCount()==0 && ImportMysql.readBack().isEmpty(),"no dirty read before commit");
            } finally {
                releaseCommit.countDown();
            }
            try {
                inFlight.get(12,TimeUnit.SECONDS);
                throw new AssertionError("client should not have received an HTTP response");
            } catch (ExecutionException expected) {
                ImportMysql.check(expected.getCause() instanceof IOException &&
                                  !(expected.getCause() instanceof HttpTimeoutException),
                                  "must close, not wait for timeout: "+expected.getCause());
                ImportMysql.check(dropped.get()==1,"exactly one suppressed result");
            }
            Files.delete(heldUpload);
            ImportMysql.check(receiptCount()==1 && ImportMysql.readBack().size()==2, "committed before drop");
            try (var reopened=HttpClient.newBuilder().connectTimeout(Duration.ofSeconds(3))
                                        .proxy(ProxySelector.of(null)).build()) {
                var found=get(reopened,address,authA,"batch-17");
                assertResponse(found,200,"registered inserted=2 existing=0");
                ImportMysql.check(found.headers().firstValue("Cache-Control").orElse("").equals("no-store"),
                                  "scoped result must not be cached");
                assertResponse(get(reopened,address,authB,"batch-17"),404,"no-committed-receipt");
                assertResponse(get(reopened,address,authB,"no-such-batch"),404,"no-committed-receipt");
                assertResponse(get(reopened,address,authB,"batch-17?supplier=supplier-a"),400,
                               "receipt-accepts-request-id-only");
                assertResponse(get(reopened,address,null,"batch-17"),401,"authentication-required");
            }
            ImportMysql.check(postCalls.get()==1 && receiptCount()==1 && ImportMysql.readBack().size()==2,
                              "GET must never submit or change import rows");
            assertResponse(post(client,good,authA,"batch-17",reordered),200,"inserted=2 existing=0");
            assertResponse(post(client,good,authA,"batch-17",original),200,"inserted=2 existing=0");
            assertResponse(post(client,good,authA,"batch-17",changed),409,"changed-manifest");
            assertResponse(post(client,good,authA,"batch-conflict",changed),409,"tracking-conflict");
            assertResponse(get(client,address,authA,"batch-conflict"),404,"no-committed-receipt");
            assertResponse(post(client,good,authA,"batch-duplicate",duplicate),422,"invalid-manifest");
            ImportMysql.check(receiptCount()==1 && ImportMysql.readBack().equals(List.of(
                new ImportMysql.Stored("supplier-a",one.order(),one.line(),one.tracking()),
                new ImportMysql.Stored("supplier-a",two.order(),two.line(),two.tracking()))), "no stale or partial writes");
            assertResponse(post(client,good,authA,"batch-conflict",cleanThird),200,"inserted=1 existing=1");
            assertResponse(post(client,good,authA,"batch-fresh",reordered),200,"inserted=0 existing=2");
            ImportMysql.check(ImportMysql.readBack().size()==3 && receiptCount()==3,"batch receipts independent of rows");
            ImportMysql.check(submit("supplier-b","batch-17",separate).equals(new ImportMysql.Result(1,0)),
                      "another supplier has its own scope");
            ImportMysql.check(receiptCount()==4 && ImportMysql.readBack().size()==4,"supplier isolation");
            assertResponse(get(client,address,authB,"batch-17"),200,"registered inserted=1 existing=0");
            assertResponse(get(client,address,authA,"batch-17"),200,"registered inserted=2 existing=0");
            assertResponse(get(client,address,authB,"batch-conflict"),404,"no-committed-receipt");
            System.out.println("receipt lookup: before commit=404; reopened GET without workbook=2/0; "
                              +"other scope and rolled-back key=404; missing login=401; GET made no writes");
            System.out.println("real HTTP disconnect after commit: stored receipt and 2 rows; same key with reordered XLSX replays inserted=2 existing=0");
            System.out.println("changed manifest=409; fresh key with row conflict rolls back both new row and receipt; duplicate line=422");
            System.out.println("corrected declined key inserts 1 / finds 1; new key same rows inserts 0 / finds 2; supplier scope has its own receipt");

            race(client,address,sameAuth,"supplier-race-same","race-same",same,original,reordered,200,
                "inserted=2 existing=0",List.of(
                    new ImportMysql.Stored("supplier-race-same",one.order(),one.line(),one.tracking()),
                    new ImportMysql.Stored("supplier-race-same",two.order(),two.line(),two.tracking())));
            race(client,address,diffAuth,"supplier-race-different","race-different",different,original,changed,409,
                "changed-manifest",List.of(
                    new ImportMysql.Stored("supplier-race-different",one.order(),one.line(),one.tracking()),
                    new ImportMysql.Stored("supplier-race-different",two.order(),two.line(),two.tracking())));
            // The first transaction did not commit a manifest binding. The queued valid
            // contender becomes the first committed receipt; neither aborted row survives.
            race(client,address,abortAuth,"supplier-race-abort","race-abort",abort,original,changed,200,
                "inserted=2 existing=0",List.of(
                    new ImportMysql.Stored("supplier-race-abort",extra.order(),extra.line(),extra.tracking()),
                    new ImportMysql.Stored("supplier-race-abort",changedOne.order(),changedOne.line(),changedOne.tracking())));
            System.out.println("3 concurrent POST races: real receipt PK lock waits; same rows=2/0, changed rows after commit=409, after rollback=2/0 from contender");
        } finally {
            for (var gate:gates.values()) gate.release().countDown();
            releaseCommit.countDown();
            http.stop(0);
            workers.close();
        }
    }
}
