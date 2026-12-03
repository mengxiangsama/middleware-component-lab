package io.github.middlewarelab.tikaupload;

import org.apache.tika.io.TikaInputStream;
import org.junit.jupiter.api.Test;

import javax.imageio.ImageIO;
import java.awt.image.BufferedImage;
import java.io.ByteArrayInputStream;
import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.nio.charset.StandardCharsets;

import static io.github.middlewarelab.tikaupload.ProofUploadPolicy.Outcome.ACCEPTED;
import static io.github.middlewarelab.tikaupload.ProofUploadPolicy.Outcome.CONTENT_TYPE_NOT_ALLOWED;
import static io.github.middlewarelab.tikaupload.ProofUploadPolicy.Outcome.FILENAME_MISMATCH;
import static org.junit.jupiter.api.Assertions.assertArrayEquals;
import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertTrue;

class ProofUploadPolicyTest {
    private final ProofUploadPolicy policy = new ProofUploadPolicy();

    @Test
    void acceptsPngAndLeavesAllBytesAvailableUntilTheCallerCloses() throws IOException {
        assertInspection("proof.PNG", png(), "image/png", ACCEPTED);
    }

    @Test
    void rejectsAnHtmlDocumentNamedPng() throws IOException {
        byte[] bytes = ("<!DOCTYPE html><html><head><title>Shipment proof</title></head>"
                + "<body>Warehouse East</body></html>").getBytes(StandardCharsets.UTF_8);

        assertInspection("proof.png", bytes, "text/html", CONTENT_TYPE_NOT_ALLOWED);
    }

    @Test
    void rejectsAPngWithAnInconsistentFilename() throws IOException {
        assertInspection("proof.txt", png(), "image/png", FILENAME_MISMATCH);
    }

    private void assertInspection(String name, byte[] bytes, String expectedType,
                                  ProofUploadPolicy.Outcome expectedOutcome) throws IOException {
        var source = new CloseTrackingStream(bytes);
        try (var upload = TikaInputStream.get(source)) {
            var inspection = policy.inspect(name, upload);

            assertEquals(expectedType, inspection.detectedType().toString());
            assertEquals(expectedOutcome, inspection.outcome());
            assertFalse(source.closed);
            assertArrayEquals(bytes, upload.readAllBytes());
            System.out.printf("%s -> %s -> %s; %d bytes still readable%n",
                    name, inspection.detectedType(), inspection.outcome(), bytes.length);
        }
        assertTrue(source.closed);
    }

    private static byte[] png() throws IOException {
        var image = new BufferedImage(2, 2, BufferedImage.TYPE_INT_RGB);
        image.setRGB(1, 1, 0x336699);

        var output = new ByteArrayOutputStream();
        assertTrue(ImageIO.write(image, "png", output), "JDK PNG writer unavailable");
        return output.toByteArray();
    }

    private static class CloseTrackingStream extends ByteArrayInputStream {
        private boolean closed;

        CloseTrackingStream(byte[] bytes) {
            super(bytes);
        }

        @Override
        public void close() {
            closed = true;
        }
    }
}
