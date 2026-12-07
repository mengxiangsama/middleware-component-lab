import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.Comparator;
import java.util.concurrent.TimeUnit;

class Verify {
    static final String REPORT = "shipment,sku,pieces\n000031,000042,2\n";
    static final int LOG_BYTES = 1024 * 1024;

    static void check(boolean yes, String what) {
        if (!yes) throw new AssertionError(what);
    }

    static void generator(Path readyFile, boolean fail) throws Exception {
        System.out.print(REPORT);
        System.out.flush();
        Files.writeString(readyFile, "generator started");
        System.err.write("D".repeat(LOG_BYTES).getBytes(StandardCharsets.US_ASCII));
        System.err.flush();
        if (fail) System.exit(7);
    }

    static ProcessBuilder generator(Path source, Path signal, boolean fail) {
        return new ProcessBuilder(Path.of(System.getProperty("java.home"), "bin", "java").toString(),
            source.toString(), "--generator", signal.toString(), Boolean.toString(fail));
    }

    static void reap(Process p) throws Exception {
        if (p.isAlive()) {
            p.destroyForcibly();
            check(p.waitFor(5, TimeUnit.SECONDS), "own child did not exit");
        }
        p.getInputStream().close();
        p.getErrorStream().close();
        p.getOutputStream().close();
    }

    static void waitForStart(Path signal, Process p) throws Exception {
        long limit = System.nanoTime() + TimeUnit.SECONDS.toNanos(5);
        while (p.isAlive() && !Files.exists(signal) && System.nanoTime() < limit) Thread.sleep(20);
        check(Files.exists(signal), "child never reached fixture write");
    }

    static boolean validate(Path source, Path scratch, String name, boolean fail, boolean merge)
        throws Exception {
        var report = scratch.resolve(name + ".csv");
        var log = scratch.resolve(name + ".log");
        var ready = scratch.resolve(name + ".ready");
        var builder = generator(source, ready, fail).redirectOutput(report.toFile());
        if (merge) builder.redirectErrorStream(true);
        else builder.redirectError(log.toFile());
        var p = builder.start();
        try {
            check(p.waitFor(8, TimeUnit.SECONDS), name + " timed out");
            check(p.exitValue() == (fail ? 7 : 0), name + " exit=" + p.exitValue());
            if (!merge) check(Files.size(log) == LOG_BYTES, "incomplete diagnostics");
            return p.exitValue() == 0 && Files.size(report) == REPORT.length() &&
                Files.readString(report).equals(REPORT);
        } finally {
            reap(p);
        }
    }

    public static void main(String[] args) throws Exception {
        if (args.length == 3 && args[0].equals("--generator")) {
            generator(Path.of(args[1]), Boolean.parseBoolean(args[2]));
            return;
        }
        check(args.length == 1, "pass the path of Verify.java");
        var source = Path.of(args[0]).toAbsolutePath();
        var scratch = Files.createTempDirectory("jdk-shipment-pipes-");
        try {
            var signal = scratch.resolve("undrained.ready");
            var backedUp = generator(source, signal, false).start();
            try {
                waitForStart(signal, backedUp);
                check(!backedUp.waitFor(700, TimeUnit.MILLISECONDS),
                    "undrained child unexpectedly completed on this environment");
            } finally {
                reap(backedUp);
            }
            check(validate(source, scratch, "split", false, false), "valid report not accepted");
            check(!validate(source, scratch, "mixed", false, true), "merged diagnostics accepted as CSV");
            check(!validate(source, scratch, "nonzero", true, false), "failed export accepted");
            System.out.println("PASS: waiting before reading stalls undrained stderr; separate files preserve exact CSV and 1 MiB diagnostics; merged output and nonzero exit rejected");
        } finally {
            try (var all = Files.walk(scratch)) {
                for (var file : all.sorted(Comparator.reverseOrder()).toList()) Files.delete(file);
            }
        }
    }
}
