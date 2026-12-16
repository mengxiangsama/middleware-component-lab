import java.io.ByteArrayInputStream;
import java.io.File;
import java.io.IOException;
import java.io.InputStream;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.List;
import org.apache.commons.io.input.CloseShieldInputStream;
import org.jeecgframework.poi.excel.ExcelImportUtil;
import org.jeecgframework.poi.excel.entity.ImportParams;
import org.springframework.web.multipart.MultipartFile;

final class VerifyStream {
    static final class Tracked extends ByteArrayInputStream {
        int closes;
        final boolean failClose;
        Tracked(byte[] data, boolean failClose) {
            super(data);
            this.failClose = failClose;
        }
        @Override public void close() throws IOException {
            if (++closes == 1 && failClose) throw new IOException("fixture close failure");
        }
    }

    static final class FreshMultipart implements MultipartFile {
        final byte[] data;
        final boolean failClose;
        final List<Tracked> opened = new ArrayList<>();
        FreshMultipart(byte[] data, boolean failClose) { this.data = data; this.failClose = failClose; }
        @Override public String getName() { return "file"; }
        @Override public String getOriginalFilename() { return "shipment.xlsx"; }
        @Override public String getContentType() { return "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"; }
        @Override public boolean isEmpty() { return data.length == 0; }
        @Override public long getSize() { return data.length; }
        @Override public byte[] getBytes() { return data.clone(); }
        @Override public InputStream getInputStream() {
            var in = new Tracked(data, failClose);
            opened.add(in);
            return in;
        }
        @Override public void transferTo(File dest) { throw new UnsupportedOperationException("in-memory fixture"); }
    }

    static List<String> parse(InputStream in) throws Exception {
        var params = new ImportParams();
        params.setHeadRows(1);
        params.setSheetName(Verify.TARGET);
        params.setNeedSave(false);
        List<Verify.Line> lines = ExcelImportUtil.importExcel(in, Verify.Line.class, params);
        return lines.stream().map(Verify.Line::getReference).toList();
    }

    static void register(MultipartFile file) throws Exception {
        List<String> refs;
        try (var owned = file.getInputStream()) {
            // The parser gets a borrowed view; the controller owns exactly one close.
            refs = parse(CloseShieldInputStream.wrap(owned));
            Verify.require(!refs.isEmpty() && refs.stream().allMatch(s -> s != null && !s.isBlank()),
                           "validate parsed references before registration");
        }
        Verify.dispatch(refs, false);
    }

    static void checkRows(List<String> expected) throws Exception {
        try (var c = Verify.connect("shipment_fixture")) {
            Verify.require(Verify.saved(c).equals(expected), "unexpected committed rows");
        }
    }

    static void checkFailure(byte[] data, boolean badContent, boolean failClose) throws Exception {
        var file = new FreshMultipart(data, failClose);
        try {
            register(file);
            throw new AssertionError("failure unexpectedly reached registration");
        } catch (Exception problem) {
            if (badContent) {
                Verify.require(Arrays.stream(problem.getStackTrace()).anyMatch(frame ->
                               frame.getClassName().startsWith("org.apache.poi.")),
                               "expected a POI parse failure, not a close or database error: " + problem);
                Verify.require(problem.getSuppressed().length == (failClose ? 1 : 0), "bad suppression count");
                if (failClose)
                    Verify.require("fixture close failure".equals(problem.getSuppressed()[0].getMessage()),
                                   "close failure was not suppressed");
            } else {
                Verify.require(problem instanceof IOException &&
                               "fixture close failure".equals(problem.getMessage()), "expected close failure");
            }
        }
        Verify.require(file.opened.size() == 1 && file.opened.getFirst().closes == 1,
                       "acquire and close precisely the consumed stream");
        checkRows(List.of());
    }

    static void exercise(byte[] valid) throws Exception {
        try (var c = Verify.connect("shipment_fixture"); var st = c.createStatement()) {
            st.executeUpdate("DELETE FROM shipment"); // clean separate synthetic case after baseline test
        }
        // Old controller pattern: the finally block closes a newly acquired stream.
        var old = new FreshMultipart(valid, false);
        try {
            Verify.require(parse(old.getInputStream()).equals(List.of(Verify.ACTIVE_ID)), "old parse baseline");
        } finally {
            old.getInputStream().close();
        }
        Verify.require(old.opened.size() == 2 && old.opened.get(0) != old.opened.get(1)
                      && old.opened.get(1).closes == 1, "old close is on a different stream");
        int firstCloses = old.opened.getFirst().closes;
        System.out.printf("two acquisitions, parser stream closes=%d, unused stream closes=1%n", firstCloses);
        if (firstCloses == 0) old.opened.getFirst().close();

        byte[] malformed = "not a workbook".getBytes(StandardCharsets.UTF_8);
        checkFailure(malformed, true, false);
        checkFailure(malformed, true, true);
        checkFailure(valid, false, true);

        var success = new FreshMultipart(valid, false);
        register(success);
        Verify.require(success.opened.size() == 1 && success.opened.getFirst().closes == 1, "single stream");
        checkRows(List.of(Verify.ACTIVE_ID));
        System.out.println("valid=1 committed row; malformed / close failure / combined failure=0; parse error stays primary");
    }
}
