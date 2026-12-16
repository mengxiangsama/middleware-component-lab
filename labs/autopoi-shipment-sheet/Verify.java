import java.io.ByteArrayInputStream;
import java.io.ByteArrayOutputStream;
import java.nio.file.*;
import java.sql.*;
import java.util.List;
import java.util.Properties;
import org.apache.poi.ss.usermodel.*;
import org.apache.poi.xssf.usermodel.XSSFWorkbook;
import org.jeecgframework.poi.excel.ExcelImportUtil;
import org.jeecgframework.poi.excel.annotation.Excel;
import org.jeecgframework.poi.excel.entity.ImportParams;
import org.jeecgframework.poi.util.PoiPublicUtil;

public class Verify {
    static final String TARGET = "待发货";
    static final String HISTORY = "历史";
    static final String ACTIVE_ID = "000042-1";
    static final String HISTORY_ID = "000099-1";

    public static class Line {
        @Excel(name = "发货行号")
        private String reference;
        public String getReference() { return reference; }
        public void setReference(String reference) { this.reference = reference; }
    }

    static void require(boolean condition, String message) {
        if (!condition) throw new AssertionError(message);
    }

    static void tab(Workbook book, String name, String id) {
        var sheet = book.createSheet(name);
        sheet.createRow(0).createCell(0).setCellValue("发货行号");
        sheet.createRow(1).createCell(0).setCellValue(id);
    }

    static byte[] fixture(String targetName, SheetVisibility targetVisibility) throws Exception {
        try (var book = new XSSFWorkbook(); var bytes = new ByteArrayOutputStream()) {
            // Put the hidden historical tab first to test that index zero is not the target.
            tab(book, HISTORY, HISTORY_ID);
            tab(book, targetName, ACTIVE_ID);
            book.setSheetHidden(0, true);
            if (targetVisibility != SheetVisibility.VISIBLE) {
                book.createSheet("说明");
                book.setSheetVisibility(1, targetVisibility);
            }
            book.write(bytes);
            return bytes.toByteArray();
        }
    }

    static List<String> parse(byte[] bytes, String name, boolean save, String folder) throws Exception {
        var params = new ImportParams();
        params.setHeadRows(1);
        if (name != null) params.setSheetName(name);
        params.setNeedSave(save);
        params.setSaveUrl(folder);
        try (var in = new ByteArrayInputStream(bytes)) {
            List<Line> rows = ExcelImportUtil.importExcel(in, Line.class, params);
            return rows.stream().map(Line::getReference).toList();
        }
    }

    // Validate the same immutable upload bytes; selection alone is not a visibility check.
    static List<String> parseVisibleTarget(byte[] bytes, String folder) throws Exception {
        try (var book = WorkbookFactory.create(new ByteArrayInputStream(bytes))) {
            int index = book.getSheetIndex(TARGET);
            if (index < 0 || book.getSheetVisibility(index) != SheetVisibility.VISIBLE)
                throw new IllegalArgumentException("缺少可见的待发货页");
            // AutoPOI compares the supplied name exactly; don't permit a case/alias mismatch.
            if (!TARGET.equals(book.getSheetName(index))) throw new IllegalArgumentException("页签名称不符");
        }
        return parse(bytes, TARGET, false, folder);
    }

    static List<Path> archives(String folder) throws Exception {
        Path path = Path.of(PoiPublicUtil.getWebRootPath(folder));
        if (!Files.exists(path)) return List.of();
        try (var files = Files.list(path)) {
            return files.filter(p -> p.getFileName().toString().endsWith(".xlsx")).toList();
        }
    }

    static void checkArchive(String folder, String secondTab) throws Exception {
        var files = archives(folder);
        require(files.size() == 1, "expected one archived workbook: " + files);
        try (var book = WorkbookFactory.create(files.getFirst().toFile())) {
            require(book.getNumberOfSheets() == 2 && book.isSheetHidden(0), "archive retains both tabs");
            require(HISTORY.equals(book.getSheetName(0)) && secondTab.equals(book.getSheetName(1)), "archive tab names");
            require(HISTORY_ID.equals(book.getSheetAt(0).getRow(1).getCell(0).getStringCellValue()), "hidden history survives archive");
        }
    }

    static Connection connect(String db) throws SQLException {
        var p = new Properties();
        p.setProperty("user", "root");
        p.setProperty("password", System.getenv("LAB_JDBC_PASSWORD"));
        p.setProperty("sslMode", "VERIFY_CA");
        p.setProperty("trustCertificateKeyStoreUrl", System.getenv("LAB_JDBC_TRUST"));
        p.setProperty("trustCertificateKeyStoreType", "PKCS12");
        p.setProperty("trustCertificateKeyStorePassword", System.getenv("LAB_JDBC_TRUST_PASSWORD"));
        p.setProperty("fallbackToSystemTrustStore", "false");
        p.setProperty("connectTimeout", "2500");
        p.setProperty("socketTimeout", "7000");
        return DriverManager.getConnection("jdbc:mysql://127.0.0.1:" + System.getenv("LAB_JDBC_PORT") + "/" + db, p);
    }

    static List<String> saved(Connection c) throws SQLException {
        try (var st = c.createStatement(); var rs = st.executeQuery("SELECT ref FROM shipment ORDER BY ref")) {
            var ids = new java.util.ArrayList<String>();
            while (rs.next()) ids.add(rs.getString(1));
            return ids;
        }
    }

    static void dispatch(List<String> rows, boolean forceDuplicate) throws SQLException {
        try (var c = connect("shipment_fixture");
             var ps = c.prepareStatement("INSERT INTO shipment(ref) VALUES (?)")) {
            c.setAutoCommit(false);
            try {
                for (var id : rows) {
                    ps.setString(1, id);
                    require(ps.executeUpdate() == 1, "expected inserted row");
                }
                if (forceDuplicate) {
                    require(saved(c).equals(rows), "expected fresh rows inside the transaction");
                    ps.setString(1, rows.getFirst());
                    ps.executeUpdate(); // Deliberate real duplicate-key rejection after first INSERT.
                    throw new AssertionError("expected duplicate-key rejection");
                }
                c.commit();
            } catch (SQLException | RuntimeException | Error e) {
                c.rollback();
                throw e;
            }
        }
    }

    public static void main(String[] args) throws Exception {
        Path root = Path.of(args[0]).toRealPath();
        Path archive = Path.of(PoiPublicUtil.getWebRootPath("archive")).toAbsolutePath().normalize();
        require(archive.equals(root.resolve("archive")) && !Files.exists(archive),
                "archive must stay inside the empty lab classes directory: " + archive);
        var valid = fixture(TARGET, SheetVisibility.VISIBLE);
        var missing = fixture("旧待发货", SheetVisibility.VISIBLE);
        try (var admin = connect(""); var st = admin.createStatement()) {
            try (var result = st.executeQuery("SELECT VERSION()")) {
                require(result.next() && result.getString(1).equals("8.0.46"), "unexpected MySQL version");
            }
            st.execute("CREATE DATABASE shipment_fixture");
            st.execute("CREATE TABLE shipment_fixture.shipment(ref VARCHAR(32) PRIMARY KEY) ENGINE=InnoDB");
        }
        require(parse(valid, null, false, "archive/default").equals(List.of(HISTORY_ID, ACTIVE_ID)), "default import includes hidden history");
        require(archives("archive/default").isEmpty(), "no archive when save off");
        System.out.println("默认读取：隐藏历史 " + HISTORY_ID + " 和待发货 " + ACTIVE_ID);

        var chosen = parse(valid, TARGET, true, "archive/rejected");
        require(chosen.equals(List.of(ACTIVE_ID)), "named import must return only the target row");
        checkArchive("archive/rejected", TARGET);
        try {
            dispatch(chosen, true);
            throw new AssertionError("expected rejected dispatch");
        } catch (SQLIntegrityConstraintViolationException e) {
            require(e.getErrorCode() == 1062, "unexpected SQL error " + e.getErrorCode());
        }
        try (var c = connect("shipment_fixture")) {
            require(saved(c).isEmpty(), "business rollback must leave zero rows");
        }
        checkArchive("archive/rejected", TARGET);
        System.out.println("按名读取 1 行，MySQL 写后失败回滚为 0，归档仍有 2 页（含隐藏历史）");

        require(parse(missing, TARGET, true, "archive/missing").isEmpty(), "missing name returns no rows");
        checkArchive("archive/missing", "旧待发货");
        System.out.println("原始调用：目标名缺失，读取 0 行，但仍产生完整归档");

        for (byte[] bytes : List.of(missing, fixture(TARGET, SheetVisibility.HIDDEN),
                                    fixture(TARGET, SheetVisibility.VERY_HIDDEN))) {
            try {
                parseVisibleTarget(bytes, "archive/guarded");
                throw new AssertionError("missing/hidden target accepted");
            } catch (IllegalArgumentException expected) {
                require(expected.getMessage().equals("缺少可见的待发货页"), "unexpected validation error");
            }
        }
        var accepted = parseVisibleTarget(valid, "archive/guarded");
        require(accepted.equals(List.of(ACTIVE_ID)), "expected only the visible target row");
        try {
            dispatch(accepted, true);
            throw new AssertionError("expected rejected guarded dispatch");
        } catch (SQLIntegrityConstraintViolationException e) {
            require(e.getErrorCode() == 1062, "unexpected SQL error");
        }
        try (var c = connect("shipment_fixture")) {
            require(saved(c).isEmpty(), "guarded failure must leave zero rows");
        }
        require(archives("archive/guarded").isEmpty(), "guarded failure must not archive");
        dispatch(accepted, false);
        try (var c = connect("shipment_fixture")) {
            require(saved(c).equals(List.of(ACTIVE_ID)), "guarded success must write only the selected row");
        }
        require(archives("archive/guarded").isEmpty(), "guarded success must not archive");
        System.out.println("先校验可见页、关自动保存：拒缺页及两种隐藏；失败 0 行/0 归档，成功仅 000042-1/0 归档");
        VerifyStream.exercise(valid);
    }
}
