package io.github.middlewarelab.tikaupload;

import org.apache.tika.io.TikaInputStream;
import org.apache.tika.metadata.Metadata;
import org.apache.tika.mime.MediaType;
import org.apache.tika.mime.MimeTypes;
import org.apache.tika.parser.ParseContext;

import java.io.IOException;
import java.util.Locale;
import java.util.Objects;

public class ProofUploadPolicy {
    private static final MediaType PNG = MediaType.parse("image/png");

    public enum Outcome {
        ACCEPTED,
        CONTENT_TYPE_NOT_ALLOWED,
        FILENAME_MISMATCH
    }

    public record Inspection(MediaType detectedType, Outcome outcome) {
    }

    public Inspection inspect(String filename, TikaInputStream upload) throws IOException {
        Objects.requireNonNull(filename, "filename");
        Objects.requireNonNull(upload, "upload");

        var detected = MimeTypes.getDefaultMimeTypes().detect(upload, new Metadata(), new ParseContext());
        if (!PNG.equals(detected)) {
            return new Inspection(detected, Outcome.CONTENT_TYPE_NOT_ALLOWED);
        }

        if (!filename.toLowerCase(Locale.ROOT).endsWith(".png")) {
            return new Inspection(detected, Outcome.FILENAME_MISMATCH);
        }

        return new Inspection(detected, Outcome.ACCEPTED);
    }
}
