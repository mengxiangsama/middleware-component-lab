package io.github.middlewarelab.pdfbox;

import org.apache.pdfbox.Loader;
import org.apache.pdfbox.pdmodel.PDDocument;
import org.apache.pdfbox.text.PDFTextStripper;

import java.io.IOException;
import java.math.BigDecimal;
import java.nio.file.Path;
import java.util.Currency;
import java.util.List;

public final class FreightInvoiceExtractor {
    public Invoice extract(Path pdf) throws IOException {
        try (PDDocument document = Loader.loadPDF(pdf.toFile())) {
            PDFTextStripper stripper = new PDFTextStripper();
            stripper.setSortByPosition(true);
            String text = stripper.getText(document);

            String number = oneValue(text, "Invoice ID");
            Currency currency = Currency.getInstance(oneValue(text, "Currency"));
            BigDecimal freightTotal = new BigDecimal(oneValue(text, "Freight total"));
            return new Invoice(number, currency, freightTotal);
        }
    }

    private String oneValue(String text, String label) {
        String prefix = label + ":";
        List<String> matches = text.lines()
                .map(String::strip)
                .filter(line -> line.startsWith(prefix))
                .map(line -> line.substring(prefix.length()).strip())
                .toList();
        if (matches.size() != 1 || matches.get(0).isBlank()) {
            throw new IllegalArgumentException("Expected one non-empty field for " + label);
        }
        return matches.get(0);
    }

    public record Invoice(String number, Currency currency, BigDecimal freightTotal) {
    }
}
