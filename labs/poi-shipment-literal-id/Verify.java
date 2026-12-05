import java.nio.file.*;
import java.util.*;
import org.apache.poi.openxml4j.opc.*;
import org.apache.poi.ss.usermodel.*;
import org.apache.poi.util.XMLHelper;
import org.apache.poi.xssf.eventusermodel.*;
import org.apache.poi.xssf.usermodel.XSSFWorkbook;
import org.xml.sax.InputSource;

class Verify {
    record Reject(String address, String reason) {}
    static void check(boolean b, Object result) {
        if(!b) throw new AssertionError(result);
    }
    static void workbook(Path file) throws Exception {
        try(var book=new XSSFWorkbook()) {
            var s=book.createSheet("Shipments");
            s.createRow(0).createCell(0).setCellValue("shipment_line_reference");
            s.createRow(1).createCell(0).setCellValue("000123");
            var number=s.createRow(2).createCell(0);
            number.setCellValue(123);
            var zeros=book.createCellStyle();
            zeros.setDataFormat(book.createDataFormat().getFormat("000000"));
            number.setCellStyle(zeros);
            var formula=s.createRow(3).createCell(0);
            formula.setCellFormula("\"000123\"");
            // Fixture only: create a saved formula result without Excel or LibreOffice.
            book.getCreationHelper().createFormulaEvaluator().evaluateFormulaCell(formula);
            s.createRow(4).createCell(0).setCellValue("000123-1");
            s.createRow(5).createCell(1).setCellValue("SKU-A");
            try(var out=Files.newOutputStream(file)) { book.write(out); }
        }
    }
    static Map<String,String> formatted(Path file) throws Exception {
        var texts=new HashMap<String,String>();
        try(var pack=OPCPackage.open(file.toFile(),PackageAccess.READ)) {
            var reader=new XSSFReader(pack);
            var xml=XMLHelper.newXMLReader();
            xml.setContentHandler(new XSSFSheetXMLHandler(reader.getStylesTable(),null,
                    new ReadOnlySharedStringsTable(pack),new XSSFSheetXMLHandler.SheetContentsHandler(){
                        @Override public void startRow(int row) {}
                        @Override public void endRow(int row) {}
                        @Override public void cell(String address,String text,Comment comment){texts.put(address,text);}
                        @Override public void headerFooter(String s,boolean isHeader,String t) {}
                    },new DataFormatter(Locale.ROOT),false));
            try(var sheet=reader.getSheetsData().next()) {xml.parse(new InputSource(sheet));}
        }
        return texts;
    }
    public static void main(String[] paths) throws Exception {
        Path file=Path.of(paths[0]);
        workbook(file);
        var text=formatted(file);
        for(String cell:List.of("A2","A3","A4")) check("000123".equals(text.get(cell)),text);
        List<String> accepted=new ArrayList<>();
        List<Reject> rejected=new ArrayList<>();
        try(var in=Files.newInputStream(file); var book=new XSSFWorkbook(in)) {
            var sheet=book.getSheetAt(0);
            for(int i=1;i<=5;i++) {
                var cell=sheet.getRow(i).getCell(0);
                String address="A"+(i+1);
                if(cell==null) rejected.add(new Reject(address,"missing"));
                else if(cell.getCellType()==CellType.FORMULA) {
                    check(cell.getCachedFormulaResultType()==CellType.STRING,"formula should have a cached string");
                    rejected.add(new Reject(address,"formula"));
                } else if(cell.getCellType()!=CellType.STRING)
                    rejected.add(new Reject(address,cell.getCellType().toString().toLowerCase(Locale.ROOT)));
                else accepted.add(cell.getStringCellValue());
            }
        }
        check(accepted.equals(List.of("000123","000123-1")),accepted);
        check(rejected.equals(List.of(new Reject("A3","numeric"),new Reject("A4","formula"),new Reject("A6","missing"))),rejected);
        System.out.println("SAX A2/A3/A4 all display 000123; typed accepted A2/A5, rejected numeric A3, formula A4, missing A6");
    }
}
