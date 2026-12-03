package io.github.middlewarelab.pdfbox;

import org.apache.pdfbox.pdmodel.PDDocument;
import org.apache.pdfbox.pdmodel.PDPage;
import org.apache.pdfbox.pdmodel.PDPageContentStream;
import org.apache.pdfbox.pdmodel.common.PDRectangle;
import org.apache.pdfbox.pdmodel.font.PDType1Font;
import org.apache.pdfbox.pdmodel.font.Standard14Fonts;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;

import java.io.IOException;
import java.math.BigDecimal;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.Currency;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertThrowsExactly;

class FreightInvoiceExtractorTest {
    @TempDir
    Path temporary;

    @Test
    void extractsLabelsAndValuesThatWereDrawnInDifferentOrder() throws IOException {
        Path pdf = temporary.resolve("synthetic-freight-invoice.pdf");
        try {
            writeInvoice(pdf,
                    new Placement(180, 680, "138.40"),
                    new Placement(48, 700, "Currency:"),
                    new Placement(180, 720, "FRT-DEMO-101"),
                    new Placement(48, 750, "Synthetic Freight Invoice"),
                    new Placement(48, 680, "Freight total:"),
                    new Placement(180, 700, "CNY"),
                    new Placement(48, 720, "Invoice ID:"));

            var invoice = new FreightInvoiceExtractor().extract(pdf);

            assertEquals(new FreightInvoiceExtractor.Invoice("FRT-DEMO-101", Currency.getInstance("CNY"),
                    new BigDecimal("138.40")), invoice);
            System.out.println("Extracted synthetic PDF fields: " + invoice);
        } finally {
            Files.deleteIfExists(pdf);
        }
    }

    @Test
    void rejectsDuplicateFreightTotals() throws IOException {
        Path pdf = temporary.resolve("synthetic-ambiguous-invoice.pdf");
        try {
            writeInvoice(pdf,
                    new Placement(48, 720, "Invoice ID: FRT-DEMO-102"),
                    new Placement(48, 700, "Currency: CNY"),
                    new Placement(48, 680, "Freight total: 18.00"),
                    new Placement(48, 660, "Freight total: 19.00"));

            var failure = assertThrowsExactly(IllegalArgumentException.class,
                    () -> new FreightInvoiceExtractor().extract(pdf));
            assertEquals("Expected one non-empty field for Freight total", failure.getMessage());
            System.out.println("Rejected ambiguous synthetic invoice: " + failure.getMessage());
        } finally {
            Files.deleteIfExists(pdf);
        }
    }

    private void writeInvoice(Path output, Placement... fields) throws IOException {
        try (PDDocument document = new PDDocument()) {
            PDPage page = new PDPage(PDRectangle.A4);
            document.addPage(page);
            var font = new PDType1Font(Standard14Fonts.FontName.HELVETICA);
            try (var content = new PDPageContentStream(document, page)) {
                for (Placement field : fields) {
                    content.beginText();
                    content.setFont(font, 12);
                    content.newLineAtOffset(field.x(), field.y());
                    content.showText(field.text());
                    content.endText();
                }
            }
            document.save(output.toFile());
        }
    }

    private record Placement(float x, float y, String text) {
    }
}
