import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.file.StandardCopyOption;
import java.time.Duration;
import java.util.List;
import java.util.Map;
import java.util.function.Function;
import java.util.stream.Collectors;

import jdk.jfr.Category;
import jdk.jfr.Event;
import jdk.jfr.Label;
import jdk.jfr.Name;
import jdk.jfr.Recording;
import jdk.jfr.StackTrace;
import jdk.jfr.consumer.RecordedEvent;
import jdk.jfr.consumer.RecordingFile;

class ShipmentExportRecording {
    static final String EVENT = "lab.ShipmentExportPhase";
    static final String SAMPLE = "shipment,freight_cents\nS-101,120\nS-102,80\n";

    @Name(EVENT)
    @Label("Shipment export phase")
    @Category({"Middleware Lab", "Shipment Export"})
    @StackTrace(false)
    static class ExportPhase extends Event {
        @Label("Diagnostic ID")
        String diagnosticId;
        String phase;
        String outcome = "FAILED";
        int rows;
    }

    static int export(String diagnosticId, Path input, Path output) throws IOException {
        var load = new ExportPhase();
        load.diagnosticId = diagnosticId;
        load.phase = "load";
        List<String> data;
        load.begin();
        try {
            var lines = Files.readAllLines(input, StandardCharsets.UTF_8);
            if (lines.isEmpty() || !lines.getFirst().equals("shipment,freight_cents")) {
                throw new IOException("unexpected CSV header");
            }
            data = lines.subList(1, lines.size());
            for (var line : data) {
                if (!line.matches("[A-Z]-[0-9]+,[0-9]+")) {
                    throw new IOException("invalid lab shipment row");
                }
            }
            load.rows = data.size();
            load.outcome = "OK";
        } finally {
            load.end();
            load.commit();
        }

        var write = new ExportPhase();
        write.diagnosticId = diagnosticId;
        write.phase = "publish";
        write.begin();
        Path stage = null;
        try {
            stage = Files.createTempFile(output.getParent(), "shipment-", ".part");
            Files.writeString(stage, "shipment,freight_cents\n" + String.join("\n", data) +
                    (data.isEmpty() ? "" : "\n"), StandardCharsets.UTF_8);
            Files.move(stage, output, StandardCopyOption.ATOMIC_MOVE);
            write.rows = data.size();
            write.outcome = "OK";
            return data.size();
        } finally {
            try {
                if (stage != null) Files.deleteIfExists(stage);
            } finally {
                write.end();
                write.commit();
            }
        }
    }

    static void require(boolean condition, String issue) {
        if (!condition) throw new AssertionError(issue);
    }

    static void expectFailure(String id, Path input, Path output) throws IOException {
        try {
            export(id, input, output);
        } catch (IOException expected) {
            return;
        }
        throw new AssertionError("expected a failed export: " + id);
    }

    static String key(RecordedEvent e) {
        return e.getString("diagnosticId") + "/" + e.getString("phase");
    }

    static void verify(Path dir, boolean enabled) throws IOException {
        var valid = Files.writeString(dir.resolve("input.csv"), SAMPLE);
        var invalid = Files.writeString(dir.resolve("invalid.csv"), "unexpected\nX\n");
        var output = dir.resolve("result.csv");
        var notPublished = dir.resolve("not-published.csv");
        var blocked = Files.createDirectory(dir.resolve("blocked.csv"));
        var original = Files.writeString(blocked.resolve("keep"), "unchanged");
        var jfr = dir.resolve("export.jfr");

        try (var recording = new Recording()) {
            if (enabled) recording.enable(ExportPhase.class).withThreshold(Duration.ZERO);
            else recording.disable(ExportPhase.class);
            recording.start();
            require(export("normal", valid, output) == 2, "normal export should return two rows");
            expectFailure("bad-input", invalid, notPublished);
            expectFailure("blocked-output", valid, blocked);
            recording.stop();
            recording.dump(jfr);
        }

        require(Files.readString(output).equals(SAMPLE), "successful file bytes differ");
        require(Files.notExists(notPublished), "invalid input published an output");
        require(Files.readString(original).equals("unchanged"), "failed publish changed existing data");
        try (var names = Files.list(dir)) {
            require(names.noneMatch(p -> p.getFileName().toString().endsWith(".part")),
                    "staging file left behind");
        }

        var events = RecordingFile.readAllEvents(jfr).stream()
                .filter(e -> e.getEventType().getName().equals(EVENT))
                .toList();
        if (!enabled) {
            require(events.isEmpty(), "disabled recording has export events");
            System.out.println("disabled: 0 phase events; same business outputs");
            return;
        }
        var byPhase = events.stream().collect(Collectors.toMap(ShipmentExportRecording::key,
                Function.identity()));
        var expected = Map.of(
                "normal/load", "OK:2", "normal/publish", "OK:2",
                "bad-input/load", "FAILED:0",
                "blocked-output/load", "OK:2", "blocked-output/publish", "FAILED:0");
        require(byPhase.keySet().equals(expected.keySet()), "unexpected phases: " + byPhase.keySet());
        for (var entry : expected.entrySet()) {
            var event = byPhase.get(entry.getKey());
            var actual = event.getString("outcome") + ":" + event.getInt("rows");
            require(actual.equals(entry.getValue()), entry.getKey() + " mismatch: " + actual);
            require(!event.getDuration().isNegative(), "negative phase duration");
        }
        System.out.println("enabled: 5 phase events; successful CSV, failed stages and cleanup verified");
    }

    public static void main(String[] args) throws IOException {
        if (args.length != 1) throw new IllegalArgumentException("pass an existing work directory");
        var root = Path.of(args[0]);
        verify(Files.createDirectory(root.resolve("enabled")), true);
        verify(Files.createDirectory(root.resolve("disabled")), false);
    }
}
