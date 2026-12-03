package io.github.middlewarelab.warehouseconfig;

import org.apache.commons.configuration2.CompositeConfiguration;
import org.apache.commons.configuration2.PropertiesConfiguration;
import org.apache.commons.configuration2.ex.ConfigurationException;

import java.io.IOException;
import java.nio.file.Files;
import java.nio.file.Path;

public record DispatchSettings(String warehouse, int maxBatchSize, int pollTimeoutSeconds, String reportPath) {
    public static DispatchSettings load(Path defaults, Path warehouseOverrides)
            throws IOException, ConfigurationException {
        var configuration = new CompositeConfiguration();
        configuration.addConfiguration(read(warehouseOverrides));
        configuration.addConfiguration(read(defaults));
        configuration.setThrowExceptionOnMissing(true);

        return new DispatchSettings(
                configuration.getString("warehouse.code"),
                configuration.getInt("dispatch.max-batch-size"),
                configuration.getInt("dispatch.poll-timeout-seconds"),
                configuration.getString("reports.path"));
    }

    private static PropertiesConfiguration read(Path file) throws IOException, ConfigurationException {
        var configuration = new PropertiesConfiguration();
        try (var reader = Files.newBufferedReader(file)) {
            configuration.read(reader);
        }
        return configuration;
    }
}
