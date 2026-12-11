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

import static java.nio.charset.StandardCharsets.UTF_8;

/** Real XLSX, HTTP loopback and MySQL. Fixed supplier in the HTTP fixture, no real dispatch. */
class ImportReceipt {
    private static final int MAX_UPLOAD = 1024 * 1024;

    static class ChangedManifest extends SQLException {
        ChangedManifest() { super("request key is already bound to different rows"); }
    }

    record OrderLine(String order, String line) {}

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

    static ImportMysql.Result submit(String supplier, String key, Path workbook) throws Exception {
        if (!ImportMysql.REFERENCE.matcher(supplier).matches() || key == null
                || !ImportMysql.REFERENCE.matcher(key).matches())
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
                db.commit();
                return result;
            } catch (Exception failure) {
                ImportMysql.rollback(db,failure);
                throw failure;
            }
        }
    }

    private static HttpResponse<String> post(HttpClient client, URI uri, String key, Path book) throws Exception {
        return client.send(HttpRequest.newBuilder(uri).timeout(Duration.ofSeconds(9))
              .header("Idempotency-Key",key).POST(HttpRequest.BodyPublishers.ofFile(book)).build(),
              HttpResponse.BodyHandlers.ofString());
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
        ImportMysql.check(Files.mismatch(original,reordered)>=0,"test must use different file bytes");

        var dropped = new java.util.concurrent.atomic.AtomicInteger();
        var http = HttpServer.create(new InetSocketAddress("127.0.0.1",0),0);
        http.createContext("/", e -> {
            try (e) {
                if (!"POST".equals(e.getRequestMethod())) {
                    e.sendResponseHeaders(405,-1); return;
                }
                byte[] bytes=e.getRequestBody().readNBytes(MAX_UPLOAD+1);
                if (bytes.length>MAX_UPLOAD) { e.sendResponseHeaders(413,-1); return; }
                var route=e.getRequestURI().getPath();
                if (!Set.of("/import","/lose-response").contains(route)) {
                    e.sendResponseHeaders(404,-1); return;
                }
                Path temp=Files.createTempFile(dir,"import-body-",".xlsx");
                int status=200;
                String body;
                try {
                    Files.write(temp,bytes);
                    var r=submit("supplier-a",e.getRequestHeaders().getFirst("Idempotency-Key"),temp);
                    if ("/lose-response".equals(route)) {
                        dropped.incrementAndGet();
                        // Close without HTTP status or response bytes after committing.
                        return;
                    }
                    body="inserted="+r.inserted()+" existing="+r.replayed();
                } catch (ChangedManifest c) { status=409; body="changed-manifest"; }
                  catch (ImportMysql.TrackingConflict c) { status=409; body="tracking-conflict"; }
                  catch (IllegalArgumentException | ImportMysql.InvalidCell c) { status=422; body="invalid-manifest"; }
                  catch (Exception c) {
                      c.printStackTrace();
                      status=500; body="fixture-failure";
                  } finally {
                    Files.deleteIfExists(temp);
                  }
                byte[] response=body.getBytes(UTF_8);
                e.sendResponseHeaders(status,response.length);
                e.getResponseBody().write(response);
            }
        });
        http.start();
        String address="http://127.0.0.1:"+http.getAddress().getPort();
        try (var client=HttpClient.newBuilder().connectTimeout(Duration.ofSeconds(3))
                                    .proxy(ProxySelector.of(null)).build()) {
            var good=URI.create(address+"/import");
            try {
                post(client,URI.create(address+"/lose-response"),"batch-17",original);
                throw new AssertionError("client should not have received an HTTP response");
            } catch (IOException expected) {
                ImportMysql.check(!(expected instanceof HttpTimeoutException), "must close, not wait for timeout");
                ImportMysql.check(dropped.get()==1,"exactly one suppressed result");
            }
            ImportMysql.check(receiptCount()==1 && ImportMysql.readBack().size()==2, "committed before drop");
            assertResponse(post(client,good,"batch-17",reordered),200,"inserted=2 existing=0");
            assertResponse(post(client,good,"batch-17",original),200,"inserted=2 existing=0");
            assertResponse(post(client,good,"batch-17",changed),409,"changed-manifest");
            assertResponse(post(client,good,"batch-conflict",changed),409,"tracking-conflict");
            assertResponse(post(client,good,"batch-duplicate",duplicate),422,"invalid-manifest");
            ImportMysql.check(receiptCount()==1 && ImportMysql.readBack().equals(List.of(
                new ImportMysql.Stored("supplier-a",one.order(),one.line(),one.tracking()),
                new ImportMysql.Stored("supplier-a",two.order(),two.line(),two.tracking()))), "no stale or partial writes");
            assertResponse(post(client,good,"batch-conflict",cleanThird),200,"inserted=1 existing=1");
            assertResponse(post(client,good,"batch-fresh",reordered),200,"inserted=0 existing=2");
            ImportMysql.check(ImportMysql.readBack().size()==3 && receiptCount()==3,"batch receipts independent of rows");
            ImportMysql.check(submit("supplier-b","batch-17",original).equals(new ImportMysql.Result(2,0)),
                      "another supplier has its own scope");
            ImportMysql.check(receiptCount()==4 && ImportMysql.readBack().size()==5,"supplier isolation");
            System.out.println("real HTTP disconnect after commit: stored receipt and 2 rows; same key with reordered XLSX replays inserted=2 existing=0");
            System.out.println("changed manifest=409; fresh key with row conflict rolls back both new row and receipt; duplicate line=422");
            System.out.println("corrected declined key inserts 1 / finds 1; new key same rows inserts 0 / finds 2; supplier scope has its own receipt");
        } finally {
            http.stop(0);
        }
    }
}
