package io.github.middlewarelab.warehouseconfig;

import org.apache.commons.configuration2.ex.ConversionException;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;

import java.io.IOException;
import java.nio.file.Files;
import java.nio.file.Path;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;

class DispatchSettingsTest {
    private static final String DEFAULTS = """
            warehouse.code=east
            dispatch.max-batch-size=50
            dispatch.poll-timeout-seconds=12
            reports.root=/local/warehouse-reports
            reports.path=${reports.root}/${warehouse.code}
            """;

    @TempDir
    Path directory;

    @Test
    void warehouseOverridesWinAndDefaultExpressionUsesValuesFromTheWholeConfiguration() throws Exception {
        Path defaults = write("defaults.properties", DEFAULTS);
        Path west = write("west.properties", """
                warehouse.code=west
                dispatch.max-batch-size=80
                reports.root=/warehouse/reports
                """);
        Path east = write("east.properties", "");

        DispatchSettings settings = DispatchSettings.load(defaults, west);
        assertEquals(new DispatchSettings("west", 80, 12, "/warehouse/reports/west"), settings);
        assertEquals(new DispatchSettings("east", 50, 12, "/local/warehouse-reports/east"),
                DispatchSettings.load(defaults, east));
        System.out.printf("west: batch=%d, timeout=%ds, report=%s%n",
                settings.maxBatchSize(), settings.pollTimeoutSeconds(), settings.reportPath());
    }

    @Test
    void invalidOverrideFailsInsteadOfFallingBackToAValidDefault() throws IOException {
        Path defaults = write("defaults.properties", DEFAULTS);
        Path west = write("west.properties", """
                warehouse.code=west
                dispatch.max-batch-size=eighty
                """);

        var error = assertThrows(ConversionException.class, () -> DispatchSettings.load(defaults, west));
        assertTrue(error.getMessage().contains("dispatch.max-batch-size"), error.getMessage());
        System.out.println("Invalid warehouse override: dispatch.max-batch-size rejected");
    }

    private Path write(String filename, String contents) throws IOException {
        return Files.writeString(directory.resolve(filename), contents);
    }
}
