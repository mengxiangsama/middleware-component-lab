import com.google.zxing.BarcodeFormat;
import com.google.zxing.qrcode.QRCodeWriter;
import org.apache.pdfbox.pdmodel.*;
import org.apache.pdfbox.pdmodel.common.PDRectangle;
import org.apache.pdfbox.pdmodel.graphics.image.LosslessFactory;
import java.awt.image.BufferedImage;
import java.io.ByteArrayOutputStream;

final class VerifyQr {
    private static byte[] label(int pages, String... values) throws Exception {
        try (var doc = new PDDocument()) {
            for (int n = 0; n < pages; n++) {
                var page = new PDPage(new PDRectangle(360, 180));
                doc.addPage(page);
                try (var canvas = new PDPageContentStream(doc, page)) {
                    int x = 15;
                    for (String value : values) {
                        var bits = new QRCodeWriter().encode(value, BarcodeFormat.QR_CODE, 300, 300);
                        var image = new BufferedImage(300, 300, BufferedImage.TYPE_INT_RGB);
                        for (int i = 0; i < 300; i++)
                            for (int j = 0; j < 300; j++)
                                image.setRGB(i, j, bits.get(i, j) ? 0 : 0xffffff);
                        canvas.drawImage(LosslessFactory.createFromImage(doc, image), x, 15, 150, 150);
                        x += 180;
                    }
                }
            }
            var output = new ByteArrayOutputStream();
            doc.save(output);
            return output.toByteArray();
        }
    }

    static void expect(byte[] bytes, LabelQr.Status expected) throws Exception {
        var actual = LabelQr.check(bytes, "P42", "000031", 2);
        if (actual != expected) throw new AssertionError(actual + " instead of " + expected);
    }

    public static void main(String[] args) throws Exception {
        String current = "LABEL:P42:000031:2";
        byte[] good = label(1, current);
        expect(good, LabelQr.Status.MATCH);
        expect(label(1, "LABEL:P42:000031:1"), LabelQr.Status.WRONG_ISSUE);
        expect(label(1, "LABEL:P43:000031:2"), LabelQr.Status.WRONG_ISSUE);
        expect(label(1, "LABEL:P42:31:2"), LabelQr.Status.WRONG_ISSUE);
        expect(label(1), LabelQr.Status.UNREADABLE);
        expect(label(1, current, "LABEL:P43:000031:2"), LabelQr.Status.MULTIPLE);
        expect(label(2, current), LabelQr.Status.FORMAT);
        expect(good, LabelQr.Status.MATCH);
        System.out.println("PDF 144dpi: match=2 wrong-issue=3 blank=blocked two-codes=blocked two-pages=blocked");
    }
}
