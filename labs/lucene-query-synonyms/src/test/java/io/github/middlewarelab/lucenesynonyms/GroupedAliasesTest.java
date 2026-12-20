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

import static io.github.middlewarelab.lucenesynonyms.PairedAliasesTest.populate;
import static io.github.middlewarelab.lucenesynonyms.TitleAliasesTest.add;
import static io.github.middlewarelab.lucenesynonyms.TitleAliasesTest.ids;
import static org.junit.jupiter.api.Assertions.*;

class GroupedAliasesTest {
    private static final String A = "快充充电宝套装";
    private static final String B = "快充移动电源组合装";
    private static final String C = "快充PowerBank Kit";
    private static final String T = "快充充电宝旅行套装";
    private static final String U = "快充移动电源旅行Kit";
    private static final String D = "快充充电器套装";
    private static final String E = "快充充电器Kit";
    private static final Map<String, Set<String>> STANDARD = Map.of(
            A, Set.of("0007"), B, Set.of("B2"), C, Set.of("C3"));
    private static final Map<String, Set<String>> TRAVEL = Map.of(
            T, Set.of("travel"), U, Set.of("travel-kit"));
    private static final Map<String, Set<String>> CHARGER = Map.of(
            D, Set.of("charger"), E, Set.of("charger-kit"));
    private static final Map<String, Set<String>> CONTROLS = Map.of(
            "快充充电宝组合装", Set.of("7"), "快充PowerBankKit", Set.of("joined"),
            "无线充电宝套装", Set.of());
    private static final Map<String, Map<String, Set<String>>> GROUPS = Map.of(
            "standard", STANDARD, "travel", TRAVEL, "charger", CHARGER);
    private static final List<String> STANDARD_IDS = List.of("0007", "B2", "C3");
    private static final List<String> TRAVEL_IDS = List.of("travel", "travel-kit");
    private static final List<String> CHARGER_IDS = List.of("charger", "charger-kit");

    private final ByteBuffersDirectory index = new ByteBuffersDirectory();
    private DirectoryReader reader;
    private IndexSearcher catalog;
    private TitleAliases aliases;

    @BeforeEach
    void load() throws IOException {
        try (var plain = new SmartChineseAnalyzer();
             var writer = new IndexWriter(index, new IndexWriterConfig(plain))) {
            populate(writer);
        }
        reader = DirectoryReader.open(index);
        catalog = new IndexSearcher(reader);
        aliases = new TitleAliases(catalog, "power");
    }

    @AfterEach
    void close() throws IOException {
        if (reader != null) reader.close();
        index.close();
    }

    private List<String> power(String text) throws IOException {
        return ids(catalog, aliases.title("power", text).query());
    }

    @Test
    void replacingDropsOneFamilyAndFlatteningMixesBoth() throws Exception {
        aliases.publishSelection(1, STANDARD, CONTROLS);
        assertEquals(STANDARD_IDS, power(A));
        aliases.publishSelection(2, TRAVEL, CONTROLS);
        assertEquals(List.of("0007"), power(A));
        assertEquals(TRAVEL_IDS, power(T));
        var combined = new HashMap<>(STANDARD);
        combined.putAll(TRAVEL);
        aliases.publishSelection(3, combined, CONTROLS);
        assertEquals(List.of("0007", "B2", "C3", "travel", "travel-kit"), power(A));
        assertEquals(power(T), power(A));
        System.out.println("PASS control: replacing 3 -> 1, flattened standard and travel " + power(A));
    }

    @Test
    void eachApprovedInputReachesOnlyItsOwnGroup() throws Exception {
        assertEquals(20, reader.numDocs());
        aliases.publishSelections(1, GROUPS, CONTROLS);
        for (String text : STANDARD.keySet()) assertEquals(STANDARD_IDS, power(text));
        for (String text : TRAVEL.keySet()) assertEquals(TRAVEL_IDS, power(text));
        for (String text : CHARGER.keySet()) assertEquals(CHARGER_IDS, power(text));
        assertEquals(List.of("C3"), power("快充PowerBank kit"));
        assertEquals(List.of("7"), power("快充充电宝组合装"));
        assertEquals(List.of("cover"), ids(catalog, aliases.title("case", A).query()));
        assertEquals(List.of("0007"), ids(catalog, aliases.sku("power", "0007")));
        assertEquals(List.of("7"), ids(catalog, aliases.sku("power", "7")));
        System.out.println("PASS independent: standard " + power(A) + ", travel " + power(T)
                + ", charger " + power(D));
    }

    @Test
    void conflictingGroupsOrOneBadCheckRejectTheEntireSnapshot() throws Exception {
        aliases.publishSelections(1, Map.of("standard", STANDARD), CONTROLS);
        var sameText = Map.of(C, Set.of("C3"), T, Set.of("travel"));
        var sameSku = Map.of("快充PowerBank kit", Set.of("C3"), T, Set.of("travel"));
        var swapped = Map.of(T, Set.of("travel-kit"), U, Set.of("travel"));
        var error = assertThrows(IllegalArgumentException.class, () -> aliases.publishSelections(2,
                Map.of("standard", STANDARD, "second", sameSku), CONTROLS));
        assertTrue(error.getMessage().contains("SKU shared"));
        assertThrows(IllegalArgumentException.class, () -> aliases.publishSelections(2,
                Map.of("standard", STANDARD, "second", sameText), CONTROLS));
        assertThrows(IllegalArgumentException.class, () -> aliases.publishSelections(2,
                Map.of("travel", swapped, "charger", CHARGER), CONTROLS));
        assertThrows(IllegalArgumentException.class, () -> aliases.publishSelections(2, GROUPS,
                Map.of("快充充电宝组合装", Set.of("0007"))));
        assertThrows(IllegalArgumentException.class, () -> aliases.publishSelections(2, GROUPS,
                Map.of(D, Set.copyOf(CHARGER_IDS))));
        assertThrows(IllegalArgumentException.class, () -> aliases.publishSelections(2, Map.of(), CONTROLS));
        assertThrows(IllegalArgumentException.class, () -> aliases.publishSelections(2,
                Map.of(" ", STANDARD), CONTROLS));
        assertThrows(IllegalArgumentException.class, () -> aliases.publishSelections(2,
                Map.of("travel", TRAVEL, "only-one", Map.of(A, Set.of("0007"))), CONTROLS));
        assertEquals(1, aliases.title("power", A).version());
        assertEquals(STANDARD_IDS, power(A));
        assertEquals(List.of("travel"), power(T));
        assertEquals(List.of("charger"), power(D));
        aliases.publishSelections(2, GROUPS, CONTROLS);
        assertEquals(TRAVEL_IDS, power(U));
        System.out.println("PASS reject: shared input, shared SKU, swapped originals and invalid controls kept v1");
    }

    @Test
    void replayChecksGroupBoundariesAndWithdrawalPreservesTheOtherGroups() throws Exception {
        var source = new HashMap<>(GROUPS);
        var inner = new HashMap<>(TRAVEL);
        var skus = new HashSet<>(Set.of("travel"));
        inner.put(T, skus);
        source.put("travel", inner);
        aliases.publishSelections(1, source, CONTROLS);
        var inflight = aliases.title("power", T);
        source.clear();
        inner.clear();
        skus.clear();
        aliases.publishSelections(1, GROUPS, CONTROLS);
        assertEquals(TRAVEL_IDS, power(T));

        // Same seven input-SKU mappings, different equivalence classes.
        var moved = Map.of("standard", Map.of(A, Set.of("0007"), B, Set.of("B2")),
                "travel", Map.of(T, Set.of("travel"), U, Set.of("travel-kit"), C, Set.of("C3")),
                "charger", CHARGER);
        assertThrows(IllegalArgumentException.class, () -> aliases.publishSelections(1, moved, CONTROLS));
        assertThrows(IllegalArgumentException.class, () -> aliases.publishSelections(1, GROUPS,
                Map.of("无线充电宝套装", Set.of())));
        assertThrows(IllegalArgumentException.class, () -> aliases.publishSelections(3, GROUPS, CONTROLS));

        aliases.publishSelections(2, Map.of("standard", STANDARD, "charger", CHARGER), CONTROLS);
        assertEquals(2, aliases.searchTitle("power", T, 10).version());
        assertEquals(List.of("travel"), power(T));
        assertEquals(List.of("travel-kit"), power(U));
        assertEquals(STANDARD_IDS, power(A));
        assertEquals(CHARGER_IDS, power(D));
        assertEquals(1, inflight.version());
        assertEquals(TRAVEL_IDS, ids(catalog, inflight.query()));
        assertThrows(IllegalArgumentException.class, () -> aliases.publishSelections(1, GROUPS, CONTROLS));
        aliases.disable(3);
        assertEquals(List.of("0007"), power(A));
        assertEquals(List.of("charger"), power(D));
        System.out.println("PASS withdraw: travel 2 -> 1, standard 3, charger 2, old plan 2; disable reset all");
    }

    @Test
    void aChangeInOnlyTheTravelGroupBlocksReaderHandoff() throws Exception {
        aliases.publishSelections(1, GROUPS, CONTROLS);
        try (var plain = new SmartChineseAnalyzer();
             var writer = new IndexWriter(index, new IndexWriterConfig(plain))) {
            writer.deleteDocuments(new Term("sku", "travel-kit"));
        }
        try (var changed = DirectoryReader.openIfChanged(reader)) {
            assertNotNull(changed);
            var next = new IndexSearcher(changed);
            assertEquals(19, changed.numDocs());
            assertEquals(STANDARD_IDS, ids(next, aliases.title("power", A).query()));
            assertEquals(List.of("travel"), ids(next, aliases.title("power", U).query()));
            assertThrows(IllegalArgumentException.class, () -> aliases.recheckSelection(next));
            assertEquals(TRAVEL_IDS, power(U));
            // The deletion is intentional. Approve a new snapshot without this group before handoff.
            aliases.publishSelections(2, Map.of("standard", STANDARD, "charger", CHARGER), CONTROLS);
            var replacement = aliases.recheckSelection(next);
            assertEquals(2, replacement.searchTitle("power", A, 10).version());
            assertEquals(STANDARD_IDS, ids(next, replacement.title("power", A).query()));
            assertEquals(CHARGER_IDS, ids(next, replacement.title("power", D).query()));
            assertEquals(List.of(), replacement.searchTitle("power", U, 10).skus());
            assertEquals(List.of("travel-kit"), power(U));
        }
        System.out.println("PASS reader: travel-kit deleted, v1 rejected on 19 docs, approved withdrawal let v2 pass");
    }

    @Test
    void twoPublishersCannotCombineTheirApprovals() throws Exception {
        var barrier = new CyclicBarrier(2);
        try (var pool = Executors.newFixedThreadPool(2)) {
            var left = pool.submit(() -> publish(barrier, "travel", TRAVEL));
            var right = pool.submit(() -> publish(barrier, "charger", CHARGER));
            boolean travelWon = left.get(10, TimeUnit.SECONDS);
            assertNotEquals(travelWon, right.get(10, TimeUnit.SECONDS));
            assertEquals(STANDARD_IDS, power(A));
            assertEquals(travelWon ? TRAVEL_IDS : List.of("travel"), power(T));
            assertEquals(travelWon ? List.of("charger") : CHARGER_IDS, power(D));
        }
        System.out.println("PASS race: competing v1 snapshots installed one complete winner");
    }

    private boolean publish(CyclicBarrier barrier, String id, Map<String, Set<String>> group) throws Exception {
        barrier.await(5, TimeUnit.SECONDS);
        try {
            aliases.publishSelections(1, Map.of("standard", STANDARD, id, group), CONTROLS);
            return true;
        } catch (IllegalArgumentException conflict) {
            assertTrue(conflict.getMessage().contains("version"));
            return false;
        }
    }
}
