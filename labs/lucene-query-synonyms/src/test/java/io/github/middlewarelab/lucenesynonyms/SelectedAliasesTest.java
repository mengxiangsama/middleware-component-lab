package io.github.middlewarelab.lucenesynonyms;

import org.apache.lucene.analysis.cn.smart.SmartChineseAnalyzer;
import org.apache.lucene.index.DirectoryReader;
import org.apache.lucene.index.IndexWriter;
import org.apache.lucene.index.IndexWriterConfig;
import org.apache.lucene.index.Term;
import org.apache.lucene.search.IndexSearcher;
import org.apache.lucene.store.ByteBuffersDirectory;
import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;

import java.io.IOException;
import java.util.HashMap;
import java.util.HashSet;
import java.util.List;
import java.util.Map;
import java.util.Set;
import java.util.concurrent.CyclicBarrier;
import java.util.concurrent.Executors;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicReference;

import static io.github.middlewarelab.lucenesynonyms.PairedAliasesTest.*;
import static io.github.middlewarelab.lucenesynonyms.TitleAliasesTest.add;
import static io.github.middlewarelab.lucenesynonyms.TitleAliasesTest.ids;
import static org.junit.jupiter.api.Assertions.*;

class SelectedAliasesTest {
    private static final String A = "快充充电宝套装";
    private static final String B = "快充移动电源组合装";
    private static final String C = "快充PowerBank Kit";
    private static final Map<String, Set<String>> SELECTED = Map.of(
            A, Set.of("0007"), B, Set.of("B2"), C, Set.of("C3"));
    private static final List<String> GROUP = List.of("0007", "B2", "C3");
    private static final Map<String, Set<String>> CONTROLS = Map.of(
            "快充充电宝组合装", Set.of("7"), "快充充电器套装", Set.of("charger"),
            "快充PowerBankKit", Set.of("joined"), "无线充电宝套装", Set.of());

    private final ByteBuffersDirectory index = new ByteBuffersDirectory();
    private DirectoryReader reader;
    private IndexSearcher searcher;
    private TitleAliases aliases;

    @BeforeEach
    void load() throws IOException {
        try (var plain = new SmartChineseAnalyzer(); var writer = new IndexWriter(index, new IndexWriterConfig(plain))) {
            populate(writer);
        }
        reader = DirectoryReader.open(index);
        searcher = new IndexSearcher(reader);
        aliases = new TitleAliases(searcher, "power");
    }

    @AfterEach
    void close() throws IOException {
        if (reader != null) reader.close();
        index.close();
    }

    private List<String> power(String text) throws IOException {
        return ids(searcher, aliases.title("power", text).query());
    }

    @Test
    void onlyTheApprovedInputsExpand() throws Exception {
        assertEquals(20, reader.numDocs());
        assertEquals(List.of("0007"), power(A));
        aliases.publish(1, NAMES, Map.of(A, Set.of("0007", "B1", "C1")));
        assertEquals(List.of("0007", "B1", "C1"), power(A));
        aliases.publishPair(2, NAMES, PACKS, "快充", Set.copyOf(SKUS), Map.of(A, Set.copyOf(SKUS)));
        assertEquals(SKUS, power(A));
        var allPairs = aliases.title("power", B);

        aliases.publishSelection(3, SELECTED, CONTROLS);
        for (int i = 0; i < TITLES.size(); i++) {
            String input = TITLES.get(i);
            assertEquals(SELECTED.containsKey(input) ? GROUP : List.of(SKUS.get(i)), power(input), input);
        }
        assertEquals(List.of("C3"), power("快充PowerBank kit"));
        assertEquals(List.of("C3"), power("快充PowerBank  Kit"));
        assertEquals(List.of("joined"), power("快充PowerBankKit"));
        assertEquals(List.of("0007"), power("充电宝套装"));
        assertEquals(List.of("travel"), power("快充充电宝旅行套装"));
        assertEquals(List.of("cover"), ids(searcher, aliases.title("case", A).query()));
        assertEquals(List.of("cover-kit"), ids(searcher, aliases.title("case", C).query()));
        assertEquals(List.of("7"), ids(searcher, aliases.sku("power", "7")));
        assertEquals(List.of("0007"), ids(searcher, aliases.sku("power", "0007")));
        assertThrows(IllegalArgumentException.class, () -> power("快充充电宝，套装"));
        assertEquals(SKUS, ids(searcher, allPairs.query()));
        assertTrue(reader.isCurrent());
        System.out.println("PASS selection: raw [0007], names [0007, B1, C1], pairs 9, selected " + power(A));
        System.out.println("PASS selection: other six unchanged, case/spacing, joined word, category and SKU isolated");
    }

    @Test
    void wrongMappingsWithTheRightUnionFailBeforeActivation() throws Exception {
        aliases.publishSelection(1, Map.of(A, Set.of("0007"), B, Set.of("B2")), CONTROLS);
        var swapped = Map.of(A, Set.of("B2"), B, Set.of("0007"), C, Set.of("C3"));
        assertThrows(IllegalArgumentException.class, () -> aliases.publishSelection(2, swapped, CONTROLS));
        assertThrows(IllegalArgumentException.class, () -> aliases.publishSelection(2, SELECTED,
                Map.of("快充充电宝组合装", Set.copyOf(GROUP))));
        assertThrows(IllegalArgumentException.class, () -> aliases.publishSelection(2, SELECTED, Map.of()));
        assertThrows(IllegalArgumentException.class, () -> aliases.publishSelection(2, SELECTED,
                Map.of(A, Set.copyOf(GROUP))));
        assertThrows(IllegalArgumentException.class, () -> aliases.publishSelection(2,
                Map.of(A, Set.of("0007"), "无线充电宝套装", Set.of()), Map.of(B, Set.of("B2"))));
        assertThrows(IllegalArgumentException.class, () -> aliases.publishSelection(2,
                Map.of(A, Set.of("0007"), "快充充电宝，套装", Set.of("0007")), CONTROLS));
        assertEquals(1, aliases.title("power", A).version());
        assertEquals(List.of("0007", "B2"), power(A));
        assertEquals(List.of("C3"), power(C));
        System.out.println("PASS selection: swapped per-phrase SKUs and false controls rejected, retained v1");
    }

    @Test
    void aNewReaderNeedsItsOwnChecksEvenWhenCategoryDidNotChange() throws Exception {
        assertThrows(IllegalStateException.class, () -> aliases.recheckSelection(searcher));
        aliases.publishSelection(1, Map.of(A, Set.of("0007"), B, Set.of("B2")), CONTROLS);
        aliases.publishSelection(2, SELECTED, CONTROLS);
        var active = new AtomicReference<>(aliases);
        try (var plain = new SmartChineseAnalyzer(); var writer = new IndexWriter(index, new IndexWriterConfig(plain))) {
            add(writer, "sleeve", "power", A + " 保护套");
        }
        try (var changed = DirectoryReader.openIfChanged(reader)) {
            assertNotNull(changed);
            var next = new IndexSearcher(changed);
            assertEquals(21, changed.numDocs());
            // Negative control: reusing the old query on a different catalog leaks the extra item.
            assertEquals(List.of("0007", "B2", "C3", "sleeve"), ids(next, aliases.title("power", A).query()));
            assertThrows(IllegalArgumentException.class, () -> active.set(active.get().recheckSelection(next)));
            assertSame(aliases, active.get());
            assertEquals(GROUP, active.get().searchTitle("power", A, 10).skus().stream().sorted().toList());

            // Correct the category in the source and publish a fresh reader, leaving old requests intact.
            try (var plain = new SmartChineseAnalyzer();
                 var writer = new IndexWriter(index, new IndexWriterConfig(plain))) {
                writer.deleteDocuments(new Term("sku", "sleeve"));
                add(writer, "sleeve", "case", A + " 保护套");
            }
            try (var fixed = DirectoryReader.openIfChanged(changed)) {
                assertNotNull(fixed);
                assertEquals(21, fixed.numDocs());
                active.set(active.get().recheckSelection(new IndexSearcher(fixed)));
                var after = active.get().searchTitle("power", B, 10);
                assertEquals(2, after.version());
                assertEquals(GROUP, after.skus().stream().sorted().toList());
                assertEquals(List.of("cover", "sleeve"),
                        active.get().searchTitle("case", A, 10).skus().stream().sorted().toList());
                assertEquals(List.of("cover"), aliases.searchTitle("case", A, 10).skus());
                active.get().publishSelection(2, SELECTED, CONTROLS);
                active.get().disable(3);
                assertEquals(List.of("0007"), active.get().searchTitle("power", A, 10).skus());
                assertEquals(GROUP, power(A));
            }
        }
        System.out.println("PASS selection: old query leaked sleeve on 21 docs; switch blocked; fixed 21 kept v2 and 3 SKUs");
    }

    @Test
    void frozenInputsExactReplayAndPartialWithdrawal() throws Exception {
        var selected = new HashMap<>(SELECTED);
        var mutable = new HashSet<>(Set.of("0007"));
        selected.put(A, mutable);
        var controls = new HashMap<>(CONTROLS);
        aliases.publishSelection(1, selected, controls);
        var inflight = aliases.title("power", A);
        selected.clear();
        mutable.clear();
        controls.clear();
        aliases.publishSelection(1, SELECTED, CONTROLS);
        assertEquals(GROUP, power(A));
        var reduced = Map.of(A, Set.of("0007"), C, Set.of("C3"));
        assertThrows(IllegalArgumentException.class, () -> aliases.publishSelection(1, reduced, CONTROLS));
        assertThrows(IllegalArgumentException.class, () -> aliases.publishSelection(1, SELECTED,
                Map.of("快充充电器套装", Set.of("charger"))));
        assertThrows(IllegalArgumentException.class, () -> aliases.disable(1));
        assertThrows(IllegalArgumentException.class, () -> aliases.publishSelection(3, reduced, CONTROLS));
        aliases.publishSelection(2, reduced, CONTROLS);
        assertEquals(List.of("0007", "C3"), power(A));
        assertEquals(List.of("B2"), power(B));
        assertThrows(IllegalArgumentException.class, () -> aliases.publishSelection(1, SELECTED, CONTROLS));
        aliases.disable(3);
        assertEquals(List.of("0007"), power(A));
        assertEquals(GROUP, ids(searcher, inflight.query()));
        System.out.println("PASS selection: frozen retry, partial withdrawal 3 -> 2 -> 1, old plan still 3");
    }

    @Test
    void competingApprovalsCannotMix() throws Exception {
        var barrier = new CyclicBarrier(2);
        try (var pool = Executors.newFixedThreadPool(2)) {
            var left = pool.submit(() -> attempt(barrier, B, "B2"));
            var right = pool.submit(() -> attempt(barrier, C, "C3"));
            boolean choseB = left.get(10, TimeUnit.SECONDS);
            assertNotEquals(choseB, right.get(10, TimeUnit.SECONDS));
            var winner = List.of("0007", choseB ? "B2" : "C3");
            assertEquals(winner, power(A));
            assertEquals(winner, power(choseB ? B : C));
            assertEquals(List.of(choseB ? "C3" : "B2"), power(choseB ? C : B));
        }
        System.out.println("PASS selection: competing v1 approvals kept one complete pair");
    }

    private boolean attempt(CyclicBarrier barrier, String text, String sku) throws Exception {
        barrier.await(5, TimeUnit.SECONDS);
        try {
            aliases.publishSelection(1, Map.of(A, Set.of("0007"), text, Set.of(sku)), CONTROLS);
            return true;
        } catch (IllegalArgumentException conflict) {
            assertTrue(conflict.getMessage().contains("version"));
            return false;
        }
    }
}
