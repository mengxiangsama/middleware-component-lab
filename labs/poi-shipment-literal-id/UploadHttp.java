import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.net.ProxySelector;
import java.net.URI;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.time.Duration;
import java.util.List;
import java.util.UUID;
import java.util.concurrent.atomic.AtomicInteger;
import jakarta.servlet.MultipartConfigElement;
import jakarta.servlet.ServletException;
import jakarta.servlet.http.HttpServlet;
import jakarta.servlet.http.HttpServletRequest;
import jakarta.servlet.http.HttpServletResponse;
import org.apache.catalina.startup.Tomcat;
import org.apache.catalina.util.ServerInfo;
import org.apache.poi.ooxml.POIXMLException;
import org.springframework.core.SpringVersion;
import org.springframework.web.multipart.MaxUploadSizeExceededException;
import org.springframework.web.multipart.MultipartException;
import org.springframework.web.multipart.MultipartFile;
import org.springframework.web.multipart.MultipartHttpServletRequest;
import org.springframework.web.multipart.support.StandardServletMultipartResolver;

/** Real loopback multipart parser and one-workbook business contract; not a production endpoint. */
class UploadHttp {
    private static final String FIELD = "file";
    private static final String SUPPLIER = "upload-fixture";
    private static final int MIB = 1024 * 1024;

    private static void reply(HttpServletResponse out, int status, String text) throws IOException {
        out.setStatus(status);
        out.setContentType("text/plain;charset=UTF-8");
        out.getWriter().write(text);
    }

    // Diagnostic only: model the old return-from-loop using the actual Spring file map.
    private static int firstOnly(MultipartHttpServletRequest multipart) {
        for (var ignored : multipart.getFileMap().values()) {
            return 1;
        }
        return 0;
    }

    private static final class Endpoint extends HttpServlet {
        private final Path dir;
        private final AtomicInteger importCalls;
        private final StandardServletMultipartResolver resolver = new StandardServletMultipartResolver();

        Endpoint(Path dir, AtomicInteger importCalls) {
            this.dir = dir;
            this.importCalls = importCalls;
            resolver.setStrictServletCompliance(true);
        }

        @Override
        protected void doPost(HttpServletRequest in, HttpServletResponse out) throws IOException, ServletException {
            if (!resolver.isMultipart(in)) {
                reply(out, 415, "multipart-form-required");
                return;
            }
            final MultipartHttpServletRequest multipart;
            try {
                multipart = resolver.resolveMultipart(in);
            } catch (MaxUploadSizeExceededException tooLarge) {
                reply(out, 413, "upload-too-large");
                return;
            } catch (MultipartException invalid) {
                reply(out, 400, "invalid-multipart");
                return;
            }
            try {
                int received = multipart.getMultiFileMap().values().stream().mapToInt(List::size).sum();
                if ("/observe".equals(in.getServletPath())) {
                    reply(out, 200, "received=" + received + " flattened=" + multipart.getFileMap().size()
                            + " firstOnly=" + firstOnly(multipart));
                    return;
                }
                List<MultipartFile> files = multipart.getFiles(FIELD);
                if (received != 1 || files.size() != 1 || files.getFirst().isEmpty()) {
                    reply(out, 400, "exactly-one-nonempty-file received=" + received);
                    return;
                }
                // The filename is not used as a path. Production takes the supplier from auth,
                // while this isolated endpoint has only a fixed fixture supplier.
                Path staging = Files.createTempFile(dir, "upload-", ".xlsx");
                try {
                    files.getFirst().transferTo(staging);
                    importCalls.incrementAndGet();
                    var result = ImportMysql.run(SUPPLIER, staging);
                    reply(out, 200, "files=1 inserted=" + result.inserted() + " replayed=" + result.replayed());
                } catch (ImportMysql.InvalidCell | POIXMLException | IllegalArgumentException badWorkbook) {
                    reply(out, 422, "invalid-workbook");
                } catch (ImportMysql.TrackingConflict conflict) {
                    reply(out, 409, "tracking-conflict");
                } catch (Exception failure) {
                    throw new ServletException("fixture import failed", failure);
                } finally {
                    Files.deleteIfExists(staging);
                }
            } finally {
                resolver.cleanupMultipart(multipart);
            }
        }
    }

    private record Upload(String field, String filename, byte[] bytes) {}

    private static HttpResponse<String> post(HttpClient client, URI uri, Upload... files) throws Exception {
        String boundary = "lab-" + UUID.randomUUID();
        var body = new ByteArrayOutputStream();
        // An ordinary form control is not a workbook.
        body.write(("--" + boundary + "\r\nContent-Disposition: form-data; name=\"note\"\r\n\r\n"
                + "fixture\r\n").getBytes(StandardCharsets.US_ASCII));
        for (var file : files) {
            body.write(("--" + boundary + "\r\nContent-Disposition: form-data; name=\"" + file.field()
                    + "\"; filename=\"" + file.filename() + "\"\r\nContent-Type: application/octet-stream\r\n\r\n")
                    .getBytes(StandardCharsets.US_ASCII));
            body.write(file.bytes());
            body.write('\r');
            body.write('\n');
        }
        body.write(("--" + boundary + "--\r\n").getBytes(StandardCharsets.US_ASCII));
        return client.send(HttpRequest.newBuilder(uri).timeout(Duration.ofSeconds(12))
                .header("Content-Type", "multipart/form-data; boundary=" + boundary)
                .POST(HttpRequest.BodyPublishers.ofByteArray(body.toByteArray())).build(),
                HttpResponse.BodyHandlers.ofString());
    }

    private static void expect(HttpResponse<String> response, int status, String body) {
        ImportMysql.check(response.statusCode() == status && response.body().equals(body),
                "expected HTTP " + status + " " + body + "; got " + response.statusCode() + " " + response.body());
    }

    public static void main(String[] args) throws Exception {
        Path dir = Path.of(args[0]);
        ImportMysql.createFixtureSchema();
        String order = ImportMysql.ORDER;
        var a = new ImportMysql.Shipment(order, order + "-1", "000042");
        var b = new ImportMysql.Shipment(order, order + "-2", "000043");
        var c = new ImportMysql.Shipment(order, order + "-3", "000999");
        byte[] primary = Files.readAllBytes(ImportMysql.fixture(dir, "first.xlsx", "", a, b));
        byte[] second = Files.readAllBytes(ImportMysql.fixture(dir, "second.xlsx", "", c));
        byte[] bad = Files.readAllBytes(ImportMysql.fixture(dir, "bad.xlsx", "NUMERIC", a, b));

        var tomcat = new Tomcat();
        tomcat.setBaseDir(Files.createDirectory(dir.resolve("tomcat")).toString());
        var context = tomcat.addContext("", Files.createDirectory(dir.resolve("webroot")).toString());
        var calls = new AtomicInteger();
        var servlet = Tomcat.addServlet(context, "upload-lab", new Endpoint(dir, calls));
        servlet.setMultipartConfigElement(new MultipartConfigElement(dir.toString(), MIB, 2L * MIB, 0));
        context.addServletMappingDecoded("/shipments", "upload-lab");
        context.addServletMappingDecoded("/observe", "upload-lab");
        tomcat.setPort(0);
        var connector = tomcat.getConnector();
        ImportMysql.check(connector.setProperty("address", "127.0.0.1"), "failed to restrict HTTP to loopback");
        tomcat.start();
        try (var client = HttpClient.newBuilder().proxy(ProxySelector.of(null))
                .connectTimeout(Duration.ofSeconds(4)).version(HttpClient.Version.HTTP_1_1).build()) {
            URI base = URI.create("http://127.0.0.1:" + connector.getLocalPort());
            URI ingest = base.resolve("/shipments");
            URI observe = base.resolve("/observe");
            var first = new Upload(FIELD, "first.xlsx", primary);
            var repeatedName = new Upload(FIELD, "second.xlsx", second);
            var differentName = new Upload("extra", "second.xlsx", second);

            expect(post(client, observe, first, repeatedName), 200, "received=2 flattened=1 firstOnly=1");
            expect(post(client, observe, first, differentName), 200, "received=2 flattened=2 firstOnly=1");
            System.out.println("real resolver: same field 2 files -> old map 1; distinct fields 2 -> old loop visits 1");

            expect(post(client, ingest), 400, "exactly-one-nonempty-file received=0");
            expect(post(client, ingest, first, repeatedName), 400, "exactly-one-nonempty-file received=2");
            expect(post(client, ingest, first, differentName), 400, "exactly-one-nonempty-file received=2");
            expect(post(client, ingest, differentName), 400, "exactly-one-nonempty-file received=1");
            expect(post(client, ingest, new Upload(FIELD, "empty.xlsx", new byte[0])),
                    400, "exactly-one-nonempty-file received=1");
            ImportMysql.check(calls.get() == 0 && ImportMysql.readBack().isEmpty(), "invalid request reached import");

            expect(post(client, ingest, new Upload(FIELD, "numeric.xlsx", bad)), 422, "invalid-workbook");
            ImportMysql.check(calls.get() == 1 && ImportMysql.readBack().isEmpty(), "invalid workbook wrote rows");
            expect(post(client, ingest, first), 200, "files=1 inserted=2 replayed=0");
            expect(post(client, ingest, first), 200, "files=1 inserted=0 replayed=2");
            var expected = List.of(new ImportMysql.Stored(SUPPLIER, a.order(), a.line(), a.tracking()),
                                   new ImportMysql.Stored(SUPPLIER, b.order(), b.line(), b.tracking()));
            ImportMysql.check(calls.get() == 3 && ImportMysql.readBack().equals(expected), ImportMysql.readBack());
            System.out.println("Spring " + SpringVersion.getVersion() + " / " + ServerInfo.getServerInfo()
                    + " / real MySQL 8.0.46 TLS");
            System.out.println("PASS: zero/two/wrong-field/empty rejected before import; bad XLSX writes 0; "
                    + "single XLSX inserts 2 lines, identical retry replays 2, stored " + expected);
        } finally {
            tomcat.stop();
            tomcat.destroy();
        }
    }
}
