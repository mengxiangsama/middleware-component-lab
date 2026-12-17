import java.io.IOException;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.Map;
import java.util.Set;
import java.util.concurrent.TimeUnit;
import org.apache.lucene.store.LockObtainFailedException;

import static java.nio.file.StandardCopyOption.ATOMIC_MOVE;
import static java.nio.file.StandardOpenOption.CREATE_NEW;

/** Two JVMs per race. All files, including the unguarded control, are lab-only. */
class VerifyPublishers extends VerifyRestart {
    private static final Map<String, Set<String>> FIRST_PROBES = Map.of(APPLE, FIRST.titles().keySet());

    // A readiness marker coordinates the test only. It never confers publication rights.
    private static void pause(Path root, String trial) throws IOException {
        Files.createFile(root.resolve(trial + ".ready"));
        if (System.in.read() != 'G') throw new IOException("controller closed");
    }

    // Negative control: both processes check release 1 before either replaces it.
    private static void unguarded(Path root, CatalogRelease next, boolean slow) throws IOException {
        var staged = next.prepare(root, SECOND, PROBES);
        var live = CatalogRelease.current(root);
        check(next.number() == live.number() + 1 && next.revision() >= live.revision());
        if (slow) pause(root, "control");
        Files.move(staged, root.resolve("CURRENT"), ATOMIC_MOVE);
    }

    private static void child(Path root, String trial) throws Exception {
        var request = CatalogRelease.read(root.resolve(trial + ".request"));
        if (trial.equals("control")) {
            unguarded(root, request, true);
        } else {
            check(request.publish(root, () -> {
                pause(root, trial);  // Real activation has acquired the lock and checked CURRENT.
                return SECOND;
            }, PROBES));
        }
    }

    private static void race(Path root, String trial, CatalogRelease request,
                             VerifyCutover.Attempt contender, boolean kill) throws Exception {
        Files.writeString(root.resolve(trial + ".request"), request.encode(), CREATE_NEW);
        var process = new ProcessBuilder(Path.of(System.getProperty("java.home"), "bin", "java").toString(),
                "-Djava.awt.headless=true", "-cp", System.getProperty("java.class.path"),
                "VerifyPublishers", root.toString(), trial)
                .redirectError(ProcessBuilder.Redirect.INHERIT)
                .redirectOutput(ProcessBuilder.Redirect.INHERIT).start();
        try {
            long deadline = System.nanoTime() + TimeUnit.SECONDS.toNanos(20);
            while (!Files.exists(root.resolve(trial + ".ready"))) {
                if (!process.isAlive() || System.nanoTime() >= deadline)
                    throw new AssertionError("publisher did not reach barrier: " + trial);
                Thread.sleep(20);
            }
            contender.run();
            check(process.isAlive());
            if (kill) {
                process.destroyForcibly();
            } else {
                process.getOutputStream().write('G');
                process.getOutputStream().flush();
            }
            check(process.waitFor(20, TimeUnit.SECONDS));
            check(kill ? process.exitValue() != 0 : process.exitValue() == 0);
        } finally {
            if (process.isAlive()) {
                process.destroyForcibly();
                check(process.waitFor(10, TimeUnit.SECONDS));
            }
        }
    }

    private static void busy(VerifyCutover.Attempt attempt) throws Exception {
        try {
            attempt.run();
            throw new AssertionError("second publisher entered");
        } catch (LockObtainFailedException expected) {
            // Do not remove the lock file or change the release number.
        }
    }

    private static CatalogRelease init(Path root) throws IOException {
        Files.createDirectory(root);
        var first = build(root, 1, FIRST, STANDARD);
        first.initialize(root, FIRST, FIRST_PROBES);
        return first;
    }

    private static void control(Path root) throws Exception {
        init(root);
        var slow = build(root, 2, SECOND, STANDARD);
        var fast = build(root, 2, SECOND, SMART);
        race(root, "control", slow, () -> {
            unguarded(root, fast, false);
            check(CatalogRelease.current(root).equals(fast));
            verify(root, 2, SMART);
        }, false);
        check(CatalogRelease.current(root).equals(slow));
        verify(root, 2, STANDARD);
        System.out.println("PASS unlocked control: release 2 SMART_CN overwritten by release 2 STANDARD");
    }

    private static void guarded(Path root) throws Exception {
        var first = init(root);
        // A job built against the old feed must not activate it after deletion.
        var stale = build(root, 2, FIRST, SMART);
        VerifyCutover.rejects("obsolete source", () -> stale.publish(root, () -> SECOND, PROBES));
        check(CatalogRelease.current(root).equals(first));
        unavailable(root, "obsolete source");
        System.out.println("PASS revision 2 blocked a stale release 2 built before deletion");

        var winner = build(root, 2, SECOND, SMART);
        var rival = build(root, 2, SECOND, STANDARD);
        race(root, "winner", winner, () -> {
            busy(() -> rival.publish(root, SECOND, PROBES));
            busy(() -> winner.publish(root, SECOND, PROBES));
            busy(() -> first.initialize(root, FIRST, FIRST_PROBES));
            check(CatalogRelease.current(root).equals(first));
            unavailable(root, "obsolete source");
        }, false);
        check(CatalogRelease.current(root).equals(winner));
        verify(root, 2, SMART);
        check(!winner.publish(root, () -> SECOND, PROBES));
        VerifyCutover.rejects("out of order", () -> rival.publish(root, SECOND, PROBES));
        var rebuilt = build(root, 2, SECOND, SMART);
        VerifyCutover.rejects("out of order", () -> rebuilt.publish(root, SECOND, PROBES));
        VerifyCutover.rejects("not a new catalog", () -> first.initialize(root, FIRST, FIRST_PROBES));
        System.out.println("PASS busy: rival, exact retry and initialize blocked; release 2 SMART_CN won");
        System.out.println("PASS exact replay unchanged; same number with other rules or directory refused");

        var next = build(root, 3, SECOND, STANDARD);
        race(root, "interrupted", next, () -> {
            busy(() -> next.publish(root, SECOND, PROBES));
            verify(root, 2, SMART);
        }, true);
        check(Files.isRegularFile(root.resolve("publish.lock")));
        check(CatalogRelease.current(root).equals(winner));
        verify(root, 2, SMART);
        var retry = CatalogRelease.read(root.resolve("interrupted.request"));
        check(retry.publish(root, () -> SECOND, PROBES));
        check(!retry.publish(root, SECOND, PROBES));
        VerifyCutover.rejects("out of order", () -> winner.publish(root, SECOND, PROBES));
        check(CatalogRelease.current(root).equals(next));
        verify(root, 3, STANDARD);
        System.out.println("PASS holder killed: lock file retained, release 2 intact; original request installed 3 once");
    }

    public static void main(String[] args) throws Exception {
        Path root = Path.of(args[0]);
        if (args.length == 1) {
            control(root.resolve("unsafe"));
            guarded(root.resolve("catalog"));
        } else if (args[1].equals("reopen")) {
            verify(root.resolve("catalog"), 3, STANDARD);
            System.out.println("PASS fresh JVM: release 3 STANDARD, Apple=[000123-1], Samsung=[000123-3], deleted=0");
        } else {
            child(root, args[1]);
        }
    }
}
