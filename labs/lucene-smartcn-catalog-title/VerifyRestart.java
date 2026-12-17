import java.io.IOException;
import java.nio.file.*;
import java.util.*;

class VerifyRestart {
    static final String A = "000123-1", B = "000123-2", C = "000123-3";
    static final String APPLE = "苹果手机", SAMSUNG = "三星手机";
    static final TitleCatalog.Snapshot FIRST = new TitleCatalog.Snapshot(1,
            Map.of(A, APPLE + " 保护套", B, APPLE + " 耳机", C, APPLE + " 数据线"));
    static final TitleCatalog.Snapshot SECOND = new TitleCatalog.Snapshot(2,
            Map.of(A, APPLE + " 保护套", C, SAMSUNG + " 数据线"));
    static final Map<String, Set<String>> PROBES = Map.of(APPLE, Set.of(A), SAMSUNG, Set.of(C));
    static final TitleCatalog.Rules STANDARD = TitleCatalog.Rules.STANDARD;
    static final TitleCatalog.Rules SMART = TitleCatalog.Rules.SMART_CN;

    static void check(boolean ok) {
        if (!ok) throw new AssertionError("wrong release or business result");
    }

    static CatalogRelease build(Path root, long number, TitleCatalog.Snapshot source,
                                TitleCatalog.Rules rules) throws IOException {
        Path dir = TitleCatalog.build(root, new TitleCatalog.Plan(number, source, rules));
        return new CatalogRelease(number, source.revision(), rules, dir.getFileName().toString());
    }

    static void verify(Path root, long number, TitleCatalog.Rules rules) throws IOException {
        try (var v = CatalogRelease.recover(root, SECOND, PROBES)) {
            check(v.plan.generation() == number && v.plan.rules() == rules);
            check(v.exact(A) == 1 && v.exact("123-1") == 0 && v.exact(B) == 0);
            check(v.phrase(APPLE).equals(Set.of(A)) && v.phrase(SAMSUNG).equals(Set.of(C)));
        }
    }

    static void unavailable(Path root, String reason) throws IOException {
        try (var ignored = CatalogRelease.recover(root, SECOND, PROBES)) {
            throw new AssertionError("served without a valid release");
        } catch (IllegalStateException | IllegalArgumentException | IOException failure) {
            if (!reason.equals(failure.getMessage())) throw failure;
        }
    }

    public static void main(String[] args) throws Exception {
        Path root = Path.of(args[0]);
        Path intent = root.resolve("request-3");
        Path current = root.resolve("CURRENT");
        switch (args[1]) {
            case "initial" -> {
                var first = build(root, 1, FIRST, STANDARD);
                first.initialize(root, FIRST, Map.of(APPLE, FIRST.titles().keySet()));
                try (var view = CatalogRelease.recover(root, FIRST, Map.of(APPLE, FIRST.titles().keySet()))) {
                    check(view.exact(B) == 1 && view.phrase(APPLE).contains(C));
                }
            }
            case "advance" -> {
                unavailable(root, "obsolete source");
                check(build(root, 2, SECOND, STANDARD).publish(root, SECOND, PROBES));
                verify(root, 2, STANDARD);
                System.out.println("PASS revision 1 blocked after deletion; release 2 rebuilt from revision 2");
            }
            case "before" -> {
                var next = build(root, 3, SECOND, SMART);
                Files.writeString(intent, next.encode(), StandardOpenOption.CREATE_NEW);
                Path pending = next.prepare(root, SECOND, PROBES);
                check(CatalogRelease.read(pending).equals(next));
                Runtime.getRuntime().halt(71);
            }
            case "restart-before" -> {
                try (var files = Files.list(root)) {
                    check(files.anyMatch(p -> p.getFileName().toString().startsWith("pending-")));
                }
                verify(root, 2, STANDARD);
                System.out.println("PASS before move: committed SmartCN ignored, restart uses release 2 STANDARD");
            }
            case "after" -> {
                check(CatalogRelease.read(intent).publish(root, SECOND, PROBES));
                Runtime.getRuntime().halt(72);
            }
            case "restart-after" -> {
                verify(root, 3, SMART);
                check(!CatalogRelease.read(intent).publish(root, SECOND, PROBES));
                var stale = build(root, 2, SECOND, STANDARD);
                VerifyCutover.rejects("out of order", () -> stale.publish(root, SECOND, PROBES));
                var conflicting = build(root, 3, SECOND, STANDARD);
                VerifyCutover.rejects("out of order", () -> conflicting.publish(root, SECOND, PROBES));
                verify(root, 3, SMART);
                System.out.println("PASS after move: release 3 SMART_CN, replay unchanged, old and conflicting requests blocked");
            }
            case "damage" -> {
                // Faults in this isolated test directory only. Do not repair by guessing an index.
                var approved = CatalogRelease.current(root);
                var changed = new TitleCatalog.Snapshot(2, Map.of(A, APPLE, C, SAMSUNG));
                VerifyCutover.rejects("wrong SKU or title",
                        () -> approved.publish(root, changed, PROBES));
                Files.delete(current);
                try {
                    CatalogRelease.recover(root, SECOND, PROBES).close();
                    throw new AssertionError("missing pointer accepted");
                } catch (NoSuchFileException expected) { /* no fallback */ }
                try {
                    approved.publish(root, SECOND, PROBES);
                    throw new AssertionError("retry recreated a missing pointer");
                } catch (NoSuchFileException expected) {
                    check(Files.notExists(current));
                }
                Files.writeString(current, "3 2 SMART_CN");
                unavailable(root, "invalid release");
                var bad = VerifyCutover.broken(root, new TitleCatalog.Plan(3, SECOND, SMART),
                        STANDARD, sku -> sku);
                Path selected = root.resolve(approved.directory());
                Files.move(selected, root.resolve("isolated"));
                Files.writeString(current, approved.encode());
                unavailable(root, "missing index");
                check(Files.notExists(selected));
                Files.move(bad, selected);
            }
            case "repair" -> {
                unavailable(root, "phrase mismatch");
                check(build(root, 4, SECOND, SMART).publish(root, SECOND, PROBES));
                System.out.println("PASS missing/truncated pointer, missing directory and wrong tokens blocked; rebuilt release 4");
            }
            case "final" -> {
                verify(root, 4, SMART);
                System.out.println("PASS restart release 4: Apple=[000123-1], Samsung=[000123-3], deleted 000123-2 absent");
            }
            default -> throw new IllegalArgumentException("unknown test");
        }
    }
}
