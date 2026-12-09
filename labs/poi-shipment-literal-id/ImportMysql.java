import java.nio.file.*;
import java.sql.*;
import java.util.*;
import java.util.regex.Pattern;
import org.apache.poi.ss.usermodel.*;
import org.apache.poi.xssf.usermodel.XSSFWorkbook;

/** Small XLSX -> InnoDB import fixture. No external provider or production orders. */
class ImportMysql {
    static final String[] HEADER = {"order_reference", "shipment_line_reference", "tracking_reference"};
    static final String ORDER = "2900000000000000001";
    static final Pattern REFERENCE = Pattern.compile("[A-Za-z0-9][A-Za-z0-9_-]{0,63}");
    record Shipment(String order, String line, String tracking) {}
    record Stored(String supplier, String order, String line, String tracking) {}
    record Result(int inserted, int replayed) {}

    static final class InvalidCell extends Exception {
        InvalidCell(String address,String detail) { super(address + ": " + detail); }
    }
    static final class TrackingConflict extends SQLException {
        TrackingConflict(String line) { super("tracking changed for existing fulfilment line " + line); }
    }

    static void check(boolean truth, Object context) {
        if (!truth) throw new AssertionError(context);
    }

    static String literal(Row row, int rowNumber, int col) throws InvalidCell {
        String address = (char)('A' + col) + Integer.toString(rowNumber + 1);
        var cell = row == null ? null : row.getCell(col, Row.MissingCellPolicy.RETURN_BLANK_AS_NULL);
        if (cell == null) throw new InvalidCell(address,"missing");
        if (cell.getCellType() != CellType.STRING) throw new InvalidCell(address,cell.getCellType().name());
        var value = cell.getStringCellValue();
        // Do not normalize, use displayed text, or silently repair lost digits.
        if (!REFERENCE.matcher(value).matches()) throw new InvalidCell(address,"invalid reference");
        return value;
    }

    static List<Shipment> read(Path file) throws Exception {
        if (Files.size(file) > 1024*1024) throw new IllegalArgumentException("workbook too large for this fixture");
        try (var in = Files.newInputStream(file); var book = new XSSFWorkbook(in)) {
            if (book.getNumberOfSheets() != 1 || !"Shipments".equals(book.getSheetName(0)))
                throw new IllegalArgumentException("expected a single Shipments sheet");
            Sheet sheet = book.getSheetAt(0);
            if (sheet.getLastRowNum() < 1 || sheet.getLastRowNum() > 1000)
                throw new IllegalArgumentException("unexpected number of rows");
            for (int col=0; col<HEADER.length; col++)
                if (!HEADER[col].equals(literal(sheet.getRow(0),0,col)))
                    throw new InvalidCell(Character.toString('A'+col)+"1","unexpected header");
            var rows = new ArrayList<Shipment>();
            for (int i=1; i<=sheet.getLastRowNum(); i++) {
                Row row = sheet.getRow(i);
                rows.add(new Shipment(literal(row,i,0),literal(row,i,1),literal(row,i,2)));
            }
            return List.copyOf(rows);
        }
    }

    static Result load(Connection conn, String supplier, Path file) throws Exception {
        if (!REFERENCE.matcher(supplier).matches()) throw new IllegalArgumentException("invalid supplier scope");
        var rows = read(file); // reject the whole file before any business write
        check(conn.getAutoCommit(),"expected a fresh connection");
        int inserted=0, replayed=0;
        conn.setAutoCommit(false);
        try (var put=conn.prepareStatement("""
                    INSERT INTO shipment_import (supplier,order_ref,line_ref,tracking_ref) VALUES (?,?,?,?)
                    """);
             var get=conn.prepareStatement("""
                    SELECT tracking_ref FROM shipment_import
                    WHERE supplier=? AND order_ref=? AND line_ref=? FOR UPDATE
                    """)) {
            for (var row : rows) {
                put.setString(1,supplier); put.setString(2,row.order()); put.setString(3,row.line());
                put.setString(4,row.tracking());
                try {
                    check(put.executeUpdate()==1,"one insert expected");
                    inserted++;
                } catch (SQLException ex) {
                    // The triplet is the only unique key in this fixture. Do not catch every SQL error as replay.
                    if (ex.getErrorCode()!=1062) throw ex;
                    get.setString(1,supplier); get.setString(2,row.order()); get.setString(3,row.line());
                    try (var current=get.executeQuery()) {
                        if (!current.next()) throw ex;
                        if (!row.tracking().equals(current.getString(1))) throw new TrackingConflict(row.line());
                    }
                    replayed++;
                }
            }
            conn.commit();
            return new Result(inserted,replayed);
        } catch (Exception failure) {
            try { conn.rollback(); }
            catch (SQLException rollbackError) { failure.addSuppressed(rollbackError); }
            throw failure;
        }
        // Caller closes this dedicated connection after either result; never reset it to implicit commit.
    }

    static Connection connect(String db) throws SQLException {
        var p = new Properties();
        p.setProperty("user","root");
        p.setProperty("password",System.getenv("LAB_JDBC_PASSWORD"));
        p.setProperty("sslMode","VERIFY_CA");
        p.setProperty("trustCertificateKeyStoreUrl",System.getenv("LAB_JDBC_TRUST"));
        p.setProperty("trustCertificateKeyStoreType","PKCS12");
        p.setProperty("trustCertificateKeyStorePassword",System.getenv("LAB_JDBC_TRUST_PASSWORD"));
        p.setProperty("fallbackToSystemTrustStore","false");
        p.setProperty("connectTimeout","2500");
        p.setProperty("socketTimeout","7000");
        return DriverManager.getConnection("jdbc:mysql://127.0.0.1:"+System.getenv("LAB_JDBC_PORT")+"/"+db,p);
    }

    static Path fixture(Path dir, String name, String badKind, Shipment... rows) throws Exception {
        Path file = dir.resolve(name);
        try (var book = new XSSFWorkbook()) {
            var sheet = book.createSheet("Shipments");
            var header = sheet.createRow(0);
            for (int i=0;i<HEADER.length;i++) header.createCell(i).setCellValue(HEADER[i]);
            for (int i=0;i<rows.length;i++) {
                var row=sheet.createRow(i+1);
                row.createCell(0).setCellValue(rows[i].order());
                row.createCell(1).setCellValue(rows[i].line());
                if (i!=rows.length-1 || badKind.isEmpty()) row.createCell(2).setCellValue(rows[i].tracking());
                else if (badKind.equals("NUMERIC")) {
                    var cell=row.createCell(2);
                    cell.setCellValue(123);
                    var mask=book.createCellStyle();
                    mask.setDataFormat(book.createDataFormat().getFormat("000000"));
                    cell.setCellStyle(mask);
                    check("000123".equals(new DataFormatter(Locale.ROOT).formatCellValue(cell)),"fixture display");
                } else if (badKind.equals("FORMULA")) {
                    row.createCell(2).setCellFormula("\"000123\"");
                }
            }
            try (var out=Files.newOutputStream(file)) { book.write(out); }
        }
        return file;
    }

    static List<Stored> readBack() throws SQLException {
        try (var db=connect("import_lab"); var cur=db.createStatement(); var r=cur.executeQuery("""
                    SELECT supplier,order_ref,line_ref,tracking_ref FROM shipment_import
                    ORDER BY supplier,order_ref,line_ref
                    """)) {
            var list = new ArrayList<Stored>();
            while (r.next()) list.add(new Stored(r.getString(1),r.getString(2),r.getString(3),r.getString(4)));
            return list;
        }
    }

    static Result run(String supplier, Path file) throws Exception {
        try (var db=connect("import_lab")) { return load(db,supplier,file); }
    }

    public static void main(String[] args) throws Exception {
        Path dir=Path.of(args[0]);
        try (var db=connect(""); var cur=db.createStatement()) {
            try (var r=cur.executeQuery("SELECT VERSION()")) {
                check(r.next() && "8.0.46".equals(r.getString(1)),"wrong server");
            }
            try (var r=cur.executeQuery("SHOW SESSION STATUS LIKE 'Ssl_cipher'")) {
                check(r.next() && !r.getString(2).isEmpty(),"expected TLS");
            }
            cur.execute("CREATE DATABASE import_lab");
            cur.execute("USE import_lab");
            cur.execute("""
                CREATE TABLE shipment_import (
                    supplier VARCHAR(64) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
                    order_ref VARCHAR(64) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
                    line_ref VARCHAR(64) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
                    tracking_ref VARCHAR(64) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
                    PRIMARY KEY (supplier,order_ref,line_ref)
                ) ENGINE=InnoDB
                """);
        }
        var a=new Shipment(ORDER,ORDER+"-1","000123");
        var b=new Shipment(ORDER,ORDER+"-2","123");
        // The supplier may reuse a line reference under a different order.
        var c=new Shipment("2900000000000000002",ORDER+"-1","CASE-1");
        var valid=fixture(dir,"valid.xlsx","",a,b,c);
        check(run("demo-A",valid).equals(new Result(3,0)),"initial insert");
        check(run("demo-A",valid).equals(new Result(0,3)),"replay");
        check(run("demo-B",fixture(dir,"other-supplier.xlsx","",a)).equals(new Result(1,0)),"supplier scope");
        var expected = List.of(new Stored("demo-A",a.order(),a.line(),a.tracking()),
                               new Stored("demo-A",b.order(),b.line(),b.tracking()),
                               new Stored("demo-A",c.order(),c.line(),c.tracking()),
                               new Stored("demo-B",a.order(),a.line(),a.tracking()));
        check(readBack().equals(expected),readBack());

        var add=new Shipment(ORDER,ORDER+"-3","000456");
        var changed=new Shipment(ORDER,a.line(),"DIFFERENT");
        try {
            run("demo-A",fixture(dir,"conflict.xlsx","",add,changed));
            throw new AssertionError("changed tracking was accepted");
        } catch (TrackingConflict ex) {
            check(ex.getMessage().contains(a.line()),"expected original line conflict");
        }
        check(readBack().equals(expected),"first new line from failed batch leaked");
        for (var kind : List.of("NUMERIC","FORMULA","missing")) {
            try {
                run("demo-A",fixture(dir,"bad-"+kind+".xlsx",kind,add,c));
                throw new AssertionError("invalid workbook was imported");
            } catch (InvalidCell ex) {
                check(ex.getMessage().equals("C3: "+kind),ex.getMessage());
            }
            check(readBack().equals(expected),"bad input changed committed rows");
        }
        check(run("demo-A",fixture(dir,"corrected.xlsx","",add,a)).equals(new Result(1,1)),"corrected batch");
        var after=new ArrayList<>(expected);
        after.add(2,new Stored("demo-A",add.order(),add.line(),add.tracking()));
        check(readBack().equals(after),readBack());
        System.out.println("PASS: literal 19-digit order + -1/-2 persisted with distinct 000123/123; order and supplier scoped");
        System.out.println("PASS: identical file 0 new/3 replay; changed tracking rolled back the preceding insert");
        System.out.println("PASS: numeric mask, formula and missing C3 rejected; corrected batch 1 new/1 replay; final five rows");
    }
}
