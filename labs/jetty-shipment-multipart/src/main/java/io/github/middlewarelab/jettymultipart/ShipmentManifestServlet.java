package io.github.middlewarelab.jettymultipart;

import jakarta.servlet.ServletException;
import jakarta.servlet.http.HttpServlet;
import jakarta.servlet.http.HttpServletRequest;
import jakarta.servlet.http.HttpServletResponse;
import jakarta.servlet.http.Part;

import java.io.IOException;
import java.io.OutputStream;
import java.nio.charset.StandardCharsets;
import java.security.DigestInputStream;
import java.security.MessageDigest;
import java.security.NoSuchAlgorithmException;
import java.util.HexFormat;
import java.util.function.Consumer;

final class ShipmentManifestServlet extends HttpServlet {
    private final Consumer<Receipt> acceptManifest;

    ShipmentManifestServlet(Consumer<Receipt> acceptManifest) {
        this.acceptManifest = acceptManifest;
    }

    @Override
    protected void doPost(HttpServletRequest request, HttpServletResponse response)
            throws ServletException, IOException {
        var parts = request.getParts();
        Receipt receipt;
        try {
            Part manifest = request.getPart("manifest");
            String warehouse = request.getParameter("warehouse");
            if (manifest == null || manifest.getSubmittedFileName() == null || manifest.getSize() == 0
                    || warehouse == null || warehouse.isBlank()) {
                response.sendError(HttpServletResponse.SC_BAD_REQUEST, "warehouse and manifest are required");
                return;
            }

            var digest = sha256();
            try (var body = new DigestInputStream(manifest.getInputStream(), digest)) {
                long bytes = body.transferTo(OutputStream.nullOutputStream());
                receipt = new Receipt(warehouse, bytes, HexFormat.of().formatHex(digest.digest()));
            }
        } finally {
            for (Part part : parts) {
                part.delete();
            }
        }

        acceptManifest.accept(receipt);
        response.setContentType("text/plain");
        response.setCharacterEncoding(StandardCharsets.UTF_8.name());
        response.getWriter().printf("%s %d %s%n", receipt.warehouse(), receipt.bytes(), receipt.sha256());
    }

    private static MessageDigest sha256() {
        try {
            return MessageDigest.getInstance("SHA-256");
        } catch (NoSuchAlgorithmException unavailable) {
            throw new IllegalStateException("SHA-256 unavailable", unavailable);
        }
    }

    record Receipt(String warehouse, long bytes, String sha256) {
    }
}
