import com.google.zxing.*;
import com.google.zxing.common.HybridBinarizer;
import com.google.zxing.multi.qrcode.QRCodeMultiReader;
import org.apache.pdfbox.Loader;
import org.apache.pdfbox.rendering.PDFRenderer;
import java.io.IOException;

/** Preflight for a trusted, single-page label template with one plain QR. */
final class LabelQr {
    enum Status { MATCH, FORMAT, UNREADABLE, MULTIPLE, WRONG_ISSUE }

    static Status check(byte[] pdf, String parcel, String tracking, long revision) throws IOException {
        if (!parcel.matches("[A-Z0-9]{1,24}") || !tracking.matches("[0-9]{6,24}") || revision <= 0)
            throw new IllegalArgumentException("invalid issue");
        String expected = "LABEL:" + parcel + ":" + tracking + ":" + revision;
        if (pdf.length == 0 || pdf.length > 1024 * 1024) return Status.FORMAT;
        try (var doc = Loader.loadPDF(pdf)) {
            if (doc.isEncrypted() || doc.getNumberOfPages() != 1) return Status.FORMAT;
            var page = doc.getPage(0);
            var box = page.getCropBox();
            if (!(box.getWidth() > 0 && box.getWidth() <= 432 &&
                  box.getHeight() > 0 && box.getHeight() <= 432) || page.getUserUnit() != 1)
                return Status.FORMAT;
            var image = new PDFRenderer(doc).renderImageWithDPI(0, 144);
            int w = image.getWidth(), h = image.getHeight();
            var pixels = new RGBLuminanceSource(w, h, image.getRGB(0, 0, w, h, null, 0, w));
            var bitmap = new BinaryBitmap(new HybridBinarizer(pixels));
            try {
                var codes = new QRCodeMultiReader().decodeMultiple(bitmap);
                if (codes.length == 0) return Status.UNREADABLE;
                if (codes.length > 1) return Status.MULTIPLE;
                return expected.equals(codes[0].getText()) ? Status.MATCH : Status.WRONG_ISSUE;
            } catch (NotFoundException missing) {
                return Status.UNREADABLE;
            }
        }
    }
}
