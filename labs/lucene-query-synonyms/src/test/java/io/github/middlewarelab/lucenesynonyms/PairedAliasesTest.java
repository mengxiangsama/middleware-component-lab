package io.github.middlewarelab.lucenesynonyms;

import org.apache.lucene.analysis.cn.smart.SmartChineseAnalyzer;
import org.apache.lucene.analysis.synonym.SolrSynonymParser;
import org.apache.lucene.index.DirectoryReader;
import org.apache.lucene.index.IndexWriter;
import org.apache.lucene.index.IndexWriterConfig;
import org.apache.lucene.search.IndexSearcher;
import org.apache.lucene.store.ByteBuffersDirectory;
import org.apache.lucene.util.QueryBuilder;
import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;

import java.io.IOException;
import java.io.StringReader;
import java.util.List;
import java.util.Map;
import java.util.Set;
import java.util.concurrent.CyclicBarrier;
import java.util.concurrent.Executors;
import java.util.concurrent.TimeUnit;

import static io.github.middlewarelab.lucenesynonyms.TitleAliasesTest.add;
import static io.github.middlewarelab.lucenesynonyms.TitleAliasesTest.ids;
import static org.junit.jupiter.api.Assertions.*;

class PairedAliasesTest {
    static final String NAMES = "充电宝,移动电源,powerbank";
    static final String PACKS = "套装,组合装,kit";
    static final List<String> SKUS = List.of("0007", "7", "A3", "B1", "B2", "B3", "C1", "C2", "C3");
    static final List<String> TITLES = List.of(
            "快充充电宝套装", "快充充电宝组合装", "快充充电宝Kit",
            "快充移动电源套装", "快充移动电源组合装", "快充移动电源Kit",
            "快充PowerBank套装", "快充PowerBank组合装", "快充PowerBank Kit");
    private static final List<String> ONE_PACK = List.of("0007", "B1", "C1");
    private static final Map<String, Set<String>> CONTROLS = Map.of(
            "快充充电器套装", Set.of("charger"), "快充充电器Kit", Set.of("charger-kit"),
            "快充PowerBankKit", Set.of("joined"), "快充充电宝旅行套装", Set.of("travel"),
            "快充充电宝套装", Set.copyOf(SKUS), "快充移动电源组合装", Set.copyOf(SKUS),
            "无线充电宝套装", Set.of());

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

    static void populate(IndexWriter writer) throws IOException {
        for (int i = 0; i < SKUS.size(); i++) add(writer, SKUS.get(i), "power", TITLES.get(i));
        add(writer, "charger", "power", "快充充电器套装");
        add(writer, "charger-kit", "power", "快充充电器Kit");
        add(writer, "joined", "power", "快充PowerBankKit");
        add(writer, "travel", "power", "快充充电宝旅行套装");
        add(writer, "travel-kit", "power", "快充移动电源旅行Kit");
        add(writer, "reverse", "power", "快充组合装充电宝");
        add(writer, "short", "power", "快充移动电源");
        add(writer, "no-speed", "power", "移动电源套装");
        add(writer, "gift", "power", "快充移动电源礼盒");
        add(writer, "cover", "case", "快充充电宝套装保护套");
        add(writer, "cover-kit", "case", "快充PowerBank Kit保护套");
    }

    @AfterEach
    void close() throws IOException {
        if (reader != null) reader.close();
        index.close();
    }

    private List<String> power(String text) throws IOException {
        return ids(searcher, aliases.title("power", text).query());
    }

    private void publish(long version) throws Exception {
        aliases.publishPair(version, NAMES, PACKS, "快充", Set.copyOf(SKUS), CONTROLS);
    }

    @Test
    void expandsAdjacentProductAndPackageTogether() throws Exception {
        assertEquals(20, reader.numDocs());
        for (int i = 0; i < TITLES.size(); i++) assertEquals(List.of(SKUS.get(i)), power(TITLES.get(i)));
        aliases.publish(1, NAMES, Map.of(TITLES.getFirst(), Set.copyOf(ONE_PACK)));
        assertEquals(ONE_PACK, power(TITLES.getFirst()));
        assertEquals(List.of("7", "B2", "C2"), power("快充移动电源组合装"));
        publish(2);
        for (String title : TITLES) assertEquals(SKUS, power(title), title);
        assertEquals(List.of("reverse"), power("快充组合装移动电源"));
        assertEquals(List.of("gift"), power("快充充电宝礼盒"));
        assertEquals(List.of("travel"), power("快充PowerBank旅行套装"));
        assertEquals(List.of("travel-kit"), power("快充充电宝旅行Kit"));
        assertEquals(List.of("cover"), ids(searcher, aliases.title("case", TITLES.getFirst()).query()));
        assertEquals(List.of("cover-kit"), ids(searcher, aliases.title("case", TITLES.getLast()).query()));
        for (String id : List.of("0007", "7")) assertEquals(List.of(id), ids(searcher, aliases.sku("power", id)));
        assertThrows(IllegalArgumentException.class, () -> power("快充充电宝，套装"));
        assertTrue(reader.isCurrent());
        System.out.println("PASS paired: 20 documents; 1 exact -> 3 by name -> all 9 spellings each find " + power(TITLES.getFirst()));
        System.out.println("PASS paired: order, gaps, other category, joined PowerBankKit and exact SKUs isolated");
    }

    @Test
    void independentPackageAliasesLeakToOtherProducts() throws Exception {
        try (var plain = new SmartChineseAnalyzer()) {
            var parser = new SolrSynonymParser(true, true, plain);
            parser.parse(new StringReader(NAMES + "\n" + PACKS));
            try (var broad = TitleAliases.expand(plain, parser.build())) {
                var query = new QueryBuilder(broad).createPhraseQuery("title", "快充充电器套装", 0);
                assertEquals(List.of("charger", "charger-kit"), ids(searcher, TitleAliases.inCategory("power", query)));
            }
        }
        var bare = power("套装");
        publish(1);
        assertEquals(List.of("charger"), power("快充充电器套装"));
        assertEquals(List.of("charger-kit"), power("快充充电器Kit"));
        assertEquals(6, bare.size());
        assertEquals(bare, power("套装"));
        assertTrue(power("充电宝").containsAll(List.of("short", "gift", "travel-kit")));
        assertEquals(10, power("充电宝套装").size()); // no fast-charge qualifier: includes no-speed
        System.out.println("PASS paired: independent groups [charger, charger-kit] -> scoped [charger]; bare package unchanged " + bare);
    }

    @Test
    void refusesAmbiguousOrIncompleteChangesAndRollsBackOneGroup() throws Exception {
        publish(1);
        publish(1);
        var inFlight = aliases.title("power", TITLES.getLast());
        // Retry identity is the ordered pair of raw rules. Preview data is not a revision.
        aliases.publishPair(1, NAMES, PACKS, "快充", Set.of("stale-check"), Map.of());
        var conflict = assertThrows(IllegalArgumentException.class, () -> aliases.publishPair(1, NAMES,
                "套装,组合装", "快充", Set.of("0007", "7", "B1", "B2", "C1", "C2"), CONTROLS));
        assertTrue(conflict.getMessage().contains("version"));
        var failures = Map.of(
                "套装,kit,kits", "duplicate after analysis",
                "套装,powerbank", "overlapping name and package terms",
                "套装,电源包", "overlapping name and package terms",
                "套装,礼盒,kit", "catalog check failed");
        for (var bad : failures.entrySet()) {
            var error = assertThrows(IllegalArgumentException.class, () -> aliases.publishPair(
                    2, NAMES, bad.getKey(), "快充", Set.copyOf(SKUS), CONTROLS));
            assertEquals(bad.getValue(), error.getMessage(), bad.getKey());
        }
        assertThrows(IllegalArgumentException.class, () -> aliases.publishPair(
                2, NAMES, PACKS, "快充", Set.copyOf(SKUS.subList(0, 8)), CONTROLS));
        assertThrows(IllegalArgumentException.class, () -> aliases.publishPair(
                2, NAMES, PACKS, "快充", Set.of(), CONTROLS));
        assertThrows(IllegalArgumentException.class, () -> aliases.publishPair(
                2, NAMES, PACKS, "快充", Set.copyOf(SKUS), Map.of()));
        assertThrows(IllegalArgumentException.class, () -> aliases.publishPair(
                2, NAMES, PACKS, "快充", Set.copyOf(SKUS), Map.of("快充充电器套装", Set.of("charger-kit"))));
        assertEquals(1, aliases.title("power", TITLES.getFirst()).version());
        assertEquals(SKUS, power(TITLES.getFirst()));

        aliases.publish(2, NAMES, Map.of(TITLES.getFirst(), Set.copyOf(ONE_PACK)));
        assertEquals(ONE_PACK, power(TITLES.getFirst()));
        assertThrows(IllegalArgumentException.class, () -> publish(1));
        aliases.disable(3);
        assertEquals(List.of("0007"), power(TITLES.getFirst()));
        assertEquals(1, inFlight.version());
        assertEquals(SKUS, ids(searcher, inFlight.query()));
        System.out.println("PASS paired: invalid releases kept v1; name-only v2=3, disabled v3=1, saved v1=9");
    }

    @Test
    void checksTheLastCombinationAndRealUserInputBeforeSwitching() throws Exception {
        publish(1);
        // Only the fourth phrase has seven terms. The first three all find the two expected SKUs.
        var longest = assertThrows(IllegalArgumentException.class, () -> aliases.publishPair(
                2, "powerbank,充电宝", "套装,旅行组合装", "快充", Set.of("0007", "C1"),
                Map.of("快充充电器套装", Set.of("charger"))));
        assertEquals("short phrases only", longest.getMessage());
        assertThrows(IllegalArgumentException.class, () -> aliases.publishPair(
                2, NAMES, PACKS, null, Set.copyOf(SKUS), CONTROLS));
        // Automatic checks insert token boundaries. A real joined query has its own contract.
        var joined = assertThrows(IllegalArgumentException.class, () -> aliases.publishPair(
                2, NAMES, PACKS, "快充", Set.copyOf(SKUS), Map.of("快充PowerBankKit", Set.copyOf(SKUS))));
        assertEquals("catalog check failed", joined.getMessage());
        assertEquals(List.of("joined"), power("快充PowerBankKit"));
        assertEquals(1, aliases.title("power", "快充移动电源组合装").version());
        assertEquals(SKUS, power("快充移动电源组合装"));
        System.out.println("PASS paired: fourth combination over six terms and false joined spelling both blocked");
    }

    @Test
    void sameVersionDifferentPackageGroupsHaveOneWinner() throws Exception {
        var left = List.of("0007", "7", "B1", "B2", "C1", "C2");
        var right = List.of("0007", "A3", "B1", "B3", "C1", "C3");
        var barrier = new CyclicBarrier(2);
        try (var pool = Executors.newFixedThreadPool(2)) {
            var a = pool.submit(() -> attempt(barrier, "套装,组合装", left));
            var b = pool.submit(() -> attempt(barrier, "套装,kit", right));
            boolean first = a.get(10, TimeUnit.SECONDS);
            assertNotEquals(first, b.get(10, TimeUnit.SECONDS));
            assertEquals(first ? left : right, power(TITLES.getFirst()));
            assertEquals(1, aliases.title("power", TITLES.getFirst()).version());
        }
        System.out.println("PASS paired: concurrent v1 with different packages kept one complete six-SKU set");
    }

    private boolean attempt(CyclicBarrier barrier, String packs, List<String> wanted) throws Exception {
        barrier.await(5, TimeUnit.SECONDS);
        try {
            aliases.publishPair(1, NAMES, packs, "快充", Set.copyOf(wanted),
                    Map.of("快充充电宝套装", Set.copyOf(wanted), "快充充电器套装", Set.of("charger")));
            return true;
        } catch (IllegalArgumentException conflict) {
            assertTrue(conflict.getMessage().contains("version"));
            return false;
        }
    }
}
