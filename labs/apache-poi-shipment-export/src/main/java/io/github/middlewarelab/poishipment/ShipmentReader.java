package io.github.middlewarelab.poishipment;

import io.github.middlewarelab.poishipment.ShipmentSheet.Shipment;
import org.apache.poi.openxml4j.opc.OPCPackage;
import org.apache.poi.openxml4j.opc.PackageAccess;
import org.apache.poi.xssf.eventusermodel.XSSFReader;

import javax.xml.stream.XMLInputFactory;
import javax.xml.stream.XMLStreamConstants;
import java.io.IOException;
import java.io.InputStream;
import java.math.BigDecimal;
import java.nio.file.Path;
import java.util.Arrays;

/** Reads only the three-column workbook produced by ShipmentSheet, in workbook order. */
public final class ShipmentReader {
    @FunctionalInterface
    public interface Visitor {
        void accept(Shipment row) throws IOException;
    }

    private ShipmentReader() {}

    public static void read(Path file, Visitor visitor) throws Exception {
        read(file, ShipmentSheet.MAX_DATA_ROWS, visitor);
    }

    static void read(Path file, int capacity, Visitor visitor) throws Exception {
        var factory = XMLInputFactory.newFactory();
        factory.setProperty(XMLInputFactory.SUPPORT_DTD, false);
        factory.setProperty(XMLInputFactory.IS_SUPPORTING_EXTERNAL_ENTITIES, false);
        try (var pkg = OPCPackage.open(file.toFile(), PackageAccess.READ)) {
            var sheets = (XSSFReader.SheetIterator) new XSSFReader(pkg).getSheetsData();
            int number = 0;
            if (!sheets.hasNext()) throw new IOException("missing sheet");
            do {
                try (var input = sheets.next()) {
                    number++;
                    String name = number == 1 ? "shipments" : "shipments-" + number;
                    if (!name.equals(sheets.getSheetName())) throw new IOException("sheet order");
                    int rows = readSheet(factory, input, visitor);
                    if (rows > capacity || (sheets.hasNext() && rows != capacity)
                            || (number > 1 && rows == 0)) throw new IOException("sheet size");
                }
            } while (sheets.hasNext());
        }
    }

    private static int readSheet(XMLInputFactory factory, InputStream in, Visitor visitor) throws Exception {
        var xml = factory.createXMLStreamReader(in);
        var fields = new String[3];
        int row = 0, column = 0;
        boolean pending = false;
        try {
            while (xml.hasNext()) {
                int event = xml.next();
                if (event == XMLStreamConstants.END_ELEMENT && "c".equals(xml.getLocalName()) && pending)
                    throw new IOException("empty cell");
                if (event == XMLStreamConstants.END_ELEMENT && "row".equals(xml.getLocalName())) {
                    if (column != 3 || pending) throw new IOException("missing field");
                    if (row == 1) {
                        if (!Arrays.equals(fields, new String[]{"运单号", "仓库", "包裹数"}))
                            throw new IOException("header");
                    } else {
                        visitor.accept(new Shipment(fields[0], fields[1], new BigDecimal(fields[2]).intValueExact()));
                    }
                }
                if (event != XMLStreamConstants.START_ELEMENT) continue;
                switch (xml.getLocalName()) {
                    case "row" -> {
                        column = 0;
                        row++;
                        if (!Integer.toString(row).equals(xml.getAttributeValue(null, "r")))
                            throw new IOException("row order");
                    }
                    case "c" -> {
                        String type = row == 1 || column < 2 ? "inlineStr" : "n";
                        if (pending || column >= 3 || !type.equals(xml.getAttributeValue(null, "t"))
                                || !("ABC".charAt(column) + Integer.toString(row)).equals(xml.getAttributeValue(null, "r")))
                            throw new IOException("cell type or position");
                        pending = true;
                    }
                    case "t", "v" -> {
                        if (!pending) throw new IOException("unexpected value");
                        fields[column++] = xml.getElementText();
                        pending = false;
                    }
                    case "f" -> throw new IOException("unexpected formula");
                }
            }
            if (row == 0) throw new IOException("missing header");
            return row - 1;
        } finally {
            xml.close();
        }
    }
}
