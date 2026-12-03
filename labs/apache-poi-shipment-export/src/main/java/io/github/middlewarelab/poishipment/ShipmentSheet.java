package io.github.middlewarelab.poishipment;

import org.apache.poi.xssf.streaming.SXSSFSheet;
import org.apache.poi.xssf.streaming.SXSSFWorkbook;

public class ShipmentSheet {
    public record Shipment(String shipmentId, String warehouse, int parcels) {
    }

    public SXSSFSheet appendTo(SXSSFWorkbook workbook, Iterable<Shipment> shipments) {
        var sheet = workbook.createSheet("shipments");
        var header = sheet.createRow(0);
        header.createCell(0).setCellValue("运单号");
        header.createCell(1).setCellValue("仓库");
        header.createCell(2).setCellValue("包裹数");

        int index = 1;
        for (var shipment : shipments) {
            var row = sheet.createRow(index++);
            row.createCell(0).setCellValue(shipment.shipmentId());
            row.createCell(1).setCellValue(shipment.warehouse());
            row.createCell(2).setCellValue(shipment.parcels());
        }
        return sheet;
    }
}
