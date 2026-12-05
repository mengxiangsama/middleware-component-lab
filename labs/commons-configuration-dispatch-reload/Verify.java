import java.io.IOException;
import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.file.StandardCopyOption;
import java.nio.file.attribute.FileTime;
import java.util.ArrayList;
import java.util.List;
import java.util.concurrent.atomic.AtomicReference;
import org.apache.commons.configuration2.PropertiesConfiguration;
import org.apache.commons.configuration2.builder.ReloadingFileBasedConfigurationBuilder;
import org.apache.commons.configuration2.builder.fluent.Parameters;
import org.apache.commons.configuration2.ex.ConfigurationException;

class Verify {
    record Settings(int batch, int retries) {
        Settings {
            if (batch < 1 || batch > 5 || retries < 0 || retries > 3 || batch * (retries + 1) > 8) {
                throw new IllegalArgumentException("dispatch safety budget");
            }
        }

        List<Integer> plan(int orders) {
            var chunks = new ArrayList<Integer>();
            while (orders > 0) {
                int group = Math.min(orders, batch);
                chunks.add(group);
                orders -= group;
            }
            return List.copyOf(chunks);
        }
    }

    static final class RuntimeSettings {
        private final ReloadingFileBasedConfigurationBuilder<PropertiesConfiguration> builder;
        private final AtomicReference<Settings> active;

        RuntimeSettings(Path file) throws ConfigurationException {
            builder = new ReloadingFileBasedConfigurationBuilder<>(PropertiesConfiguration.class)
                    .configure(new Parameters().properties()
                        .setFile(file.toFile()).setEncoding("UTF-8").setReloadingRefreshDelay(0L));
            active = new AtomicReference<>(read());
            builder.getReloadingController().checkForReloading(null);
        }

        private Settings read() throws ConfigurationException {
            var c = builder.getConfiguration();
            return new Settings(c.getInt("dispatch.max-batch"), c.getInt("dispatch.retries"));
        }

        // One scheduler calls refresh; workers call beginBatch without touching raw configuration.
        String refresh() {
            if (!builder.getReloadingController().checkForReloading(null)) return "unchanged";
            try {
                active.set(read());
                return "accepted";
            } catch (ConfigurationException | RuntimeException e) {
                return "rejected";
            }
        }

        Settings beginBatch() { return active.get(); }
    }

    static void write(Path file, int generation, int batch, int retries) throws IOException {
        Path next = file.resolveSibling("next.properties");
        Files.writeString(next, "dispatch.max-batch=" + batch + "\ndispatch.retries=" + retries + "\n");
        Files.setLastModifiedTime(next, FileTime.fromMillis(1_800_000_000_000L + generation * 2000L));
        Files.move(next, file, StandardCopyOption.ATOMIC_MOVE, StandardCopyOption.REPLACE_EXISTING);
    }

    static void equal(Object got, Object want) {
        if (!got.equals(want)) throw new AssertionError("expected " + want + ", got " + got);
    }

    public static void main(String[] args) throws Exception {
        var cfg = Path.of(args[0]).resolve("dispatch.properties");
        write(cfg, 0, 2, 1);
        var runtime = new RuntimeSettings(cfg);
        Settings inFlight = runtime.beginBatch();
        equal(inFlight.plan(5), List.of(2, 2, 1));
        equal(runtime.refresh(), "unchanged");

        write(cfg, 1, 4, 2); // each field is valid alone; together they allow 12 attempts.
        equal(runtime.refresh(), "rejected");
        equal(runtime.beginBatch(), new Settings(2, 1));
        equal(runtime.refresh(), "unchanged");

        write(cfg, 2, 3, 1);
        equal(runtime.refresh(), "accepted");
        equal(runtime.beginBatch().plan(5), List.of(3, 2));
        equal(inFlight.plan(5), List.of(2, 2, 1));
        equal(runtime.refresh(), "unchanged");
        System.out.println("invalid 4×3 rejected; active remains 2/1; next batch uses 3/1; in-flight keeps 2/1");
    }
}
