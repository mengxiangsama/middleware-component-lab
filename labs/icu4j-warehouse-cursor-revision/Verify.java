import com.ibm.icu.text.Collator;
import com.ibm.icu.util.ULocale;
import java.util.ArrayList;
import java.util.Comparator;
import java.util.HashSet;
import java.util.List;
import java.util.Objects;

class Verify {
    record Warehouse(String id, String name) {}
    record Scope(String rule, String icuRules, long catalogVersion) {}
    record Cursor(Scope scope, Warehouse anchor) {}
    record Page(List<Warehouse> rows, Cursor next) {}

    static class Listing {
        final Scope scope;
        final List<Warehouse> catalog;
        final Comparator<Warehouse> order;

        Listing(String locale, long generation, List<Warehouse> catalog) {
            var collator = Collator.getInstance(ULocale.forLanguageTag(locale)).freeze();
            scope = new Scope(locale, collator.getVersion().toString(), generation);
            order = Comparator.<Warehouse, String>comparing(Warehouse::name, collator)
                .thenComparing(Warehouse::id);
            this.catalog = List.copyOf(catalog);
        }

        Page page(Cursor cursor, int limit) {
            if (limit < 1) throw new IllegalArgumentException("invalid page size");
            if (cursor != null && !scope.equals(cursor.scope()))
                throw new IllegalArgumentException("CURSOR_RESTART");
            var candidates = after(cursor == null ? null : cursor.anchor());
            var selected = List.copyOf(candidates.subList(0, Math.min(limit, candidates.size())));
            return new Page(selected, candidates.size() <= limit ? null :
                new Cursor(scope, selected.getLast()));
        }

        List<Warehouse> after(Warehouse anchor) {
            return catalog.stream().sorted(order)
                .filter(w -> anchor == null || order.compare(w, anchor) > 0)
                .toList();
        }
    }

    static List<String> ids(List<Warehouse> rows) {
        return rows.stream().map(Warehouse::id).toList();
    }

    static List<String> traverse(Listing listing) {
        var all = new ArrayList<String>();
        Cursor cursor = null;
        do {
            var page = listing.page(cursor, 2);
            all.addAll(ids(page.rows()));
            cursor = page.next();
        } while (cursor != null);
        return all;
    }

    static void eq(Object actual, Object expected) {
        if (!Objects.equals(actual, expected))
            throw new AssertionError("expected " + expected + "; got " + actual);
    }

    static void mustRestart(Listing listing, Cursor cursor) {
        try {
            listing.page(cursor, 2);
            throw new AssertionError("incompatible cursor accepted");
        } catch (IllegalArgumentException exc) {
            eq(exc.getMessage(), "CURSOR_RESTART");
        }
    }

    public static void main(String[] args) {
        var rows = List.of(new Warehouse("BJ2","北京仓"), new Warehouse("SH","上海仓"),
            new Warehouse("HZ","杭州仓"), new Warehouse("GZ","广州仓"),
            new Warehouse("BJ1","北京仓"), new Warehouse("AQ","安庆仓"));
        var pinyin = new Listing("zh-Hans-u-co-pinyin", 7, rows);
        var stroke = new Listing("zh-Hans-u-co-stroke", 7, rows);
        var p1 = pinyin.page(null, 2);
        eq(ids(p1.rows()), List.of("AQ","BJ1"));
        eq(ids(pinyin.page(p1.next(), 2).rows()), List.of("BJ2","GZ"));

        // Deliberately ignore the rule ID and apply the old anchor in the new order.
        var naive = new ArrayList<>(ids(p1.rows()));
        naive.addAll(ids(stroke.after(p1.next().anchor())));
        var expected = new HashSet<>(ids(rows));
        var seen = new HashSet<>(naive);
        if (seen.equals(expected) || seen.size() == naive.size())
            throw new AssertionError("expected both omitted and repeated warehouses: " + naive);
        mustRestart(stroke, p1.next());
        mustRestart(new Listing("zh-Hans-u-co-pinyin", 8, rows), p1.next());
        var mismatchedRules = new Cursor(
            new Scope(pinyin.scope.rule(), "different", 7), p1.next().anchor());
        mustRestart(pinyin, mismatchedRules);
        var fresh = traverse(stroke);
        eq(new HashSet<>(fresh), expected);
        eq(fresh.size(), rows.size());
        eq(fresh, ids(stroke.after(null)));
        System.out.println("pinyin=" + traverse(pinyin) + "; mixed=" + naive + "; restart=" + fresh);
    }
}
