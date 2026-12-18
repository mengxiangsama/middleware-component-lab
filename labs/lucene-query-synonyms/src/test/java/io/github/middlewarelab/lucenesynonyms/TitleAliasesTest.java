package io.github.middlewarelab.lucenesynonyms;

import org.apache.lucene.analysis.cn.smart.SmartChineseAnalyzer;
import org.apache.lucene.document.Document;
import org.apache.lucene.document.Field;
import org.apache.lucene.document.StringField;
import org.apache.lucene.document.TextField;
import org.apache.lucene.index.DirectoryReader;
import org.apache.lucene.index.IndexWriter;
import org.apache.lucene.index.IndexWriterConfig;
import org.apache.lucene.search.IndexSearcher;
import org.apache.lucene.search.Query;
import org.apache.lucene.store.ByteBuffersDirectory;
import org.apache.lucene.util.QueryBuilder;
import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;

import java.io.IOException;
import java.util.ArrayList;
import java.util.List;
import java.util.Map;
import java.util.Set;
import java.util.concurrent.CyclicBarrier;
import java.util.concurrent.Executors;
import java.util.concurrent.TimeUnit;

import static org.junit.jupiter.api.Assertions.*;

class TitleAliasesTest {
    private static final String RULE = "充电宝,移动电源,powerbank";
    private static final String A = "快充充电宝套装";
    private static final String B = "快充移动电源套装";
    private static final String C = "快充PowerBank套装";
    private static final List<String> ALL = List.of("0007", "7", "P3");
    private static final Map<String, Set<String>> CHECKS = Map.of(
            A, Set.copyOf(ALL), B, Set.copyOf(ALL), C, Set.copyOf(ALL),
            "快充充电器套装", Set.of("charger"), "无线充电宝套装", Set.of());

    private final ByteBuffersDirectory index = new ByteBuffersDirectory();
    private DirectoryReader reader;
    private IndexSearcher searcher;
    private TitleAliases service;

    @BeforeEach
    void load() throws IOException {
        try (var plain = new SmartChineseAnalyzer(); var writer = new IndexWriter(index, new IndexWriterConfig(plain))) {
            add(writer, "0007", "power", A);
            add(writer, "7", "power", B);
            add(writer, "P3", "power", C);
            add(writer, "charger", "power", "快充充电器套装");
            add(writer, "inserted", "power", "快充充电宝旅行套装");
            add(writer, "reverse", "power", "移动电源快充套装");
            add(writer, "short", "power", "快充充电宝");
            add(writer, "prefix", "power", "充电宝套装");
            add(writer, "split", "power", "快充充电，宝套装");
            add(writer, "case1", "case", A + "保护套");
            add(writer, "case2", "case", B + "保护套");
        }
        reader = DirectoryReader.open(index);
        searcher = new IndexSearcher(reader);
        service = new TitleAliases(searcher, "power");
    }

    @AfterEach
    void close() throws IOException {
        if (reader != null) reader.close();
        index.close();
    }

    static void add(IndexWriter writer, String sku, String category, String title) throws IOException {
        var doc = new Document();
        doc.add(new StringField("sku", sku, Field.Store.YES));
        doc.add(new StringField("category", category, Field.Store.NO));
        doc.add(new TextField("title", title, Field.Store.NO));
        writer.addDocument(doc);
    }

    private List<String> ids(Query query) throws IOException {
        return ids(searcher, query);
    }

    static List<String> ids(IndexSearcher searcher, Query query) throws IOException {
        var ids = new ArrayList<String>();
        var fields = searcher.storedFields();
        for (var hit : searcher.search(query, searcher.getIndexReader().numDocs()).scoreDocs) {
            ids.add(fields.document(hit.doc).get("sku"));
        }
        ids.sort(String::compareTo);
        return ids;
    }

    private List<String> power(String text) throws IOException {
        return ids(service.title("power", text).query());
    }

    @Test
    void expandsUnequalPathsOnlyInTheSelectedCategory() throws Exception {
        assertEquals(List.of("0007", "inserted", "prefix", "short"), power("充电宝"));
        assertEquals(List.of("0007"), power(A));
        assertEquals(List.of("7"), power(B));
        assertEquals(List.of("P3"), power(C));
        service.publish(1, RULE, CHECKS);
        var loose = List.of("0007", "7", "P3", "inserted", "prefix", "reverse", "short");
        for (var text : List.of("充电宝", "移动电源", "powerbank")) assertEquals(loose, power(text));
        System.out.println("PASS power category: bare aliases each hit 7, qualified phrases each hit 3");
        for (var text : List.of(A, B, C)) assertEquals(ALL, power(text));
        assertEquals(List.of("case1"), ids(service.title("case", A).query()));
        assertEquals(List.of("case2"), ids(service.title("case", B).query()));
        assertEquals(List.of("0007"), ids(service.sku("power", "0007")));
        assertEquals(List.of("7"), ids(service.sku("power", "7")));
        assertEquals(List.of(), ids(service.sku("case", "0007")));
        assertEquals(List.of(), ids(service.sku("power", "powerbank")));
        assertEquals(List.of("inserted"), power("快充充电宝旅行套装"));
        assertEquals(List.of("reverse"), power("移动电源快充套装"));
        assertEquals(11, reader.numDocs());
        assertTrue(reader.isCurrent());
        System.out.println("PASS same 11 products: [0007], [7], [P3] -> each " + power(A));
        System.out.println("PASS case1 and case2 stayed separate; SKU 0007 != 7; prefix, suffix and order required");
    }

    @Test
    void doesNotBridgeRemovedDelimiters() throws Exception {
        String separated = "快充充电，宝套装";
        try (var plain = new SmartChineseAnalyzer(); var raw = TitleAliases.expand(plain, TitleAliases.parse(RULE))) {
            var original = new QueryBuilder(plain).createPhraseQuery("title", separated, 0);
            var unsafe = new QueryBuilder(raw).createPhraseQuery("title", separated, 0);
            assertEquals(List.of("split"), ids(TitleAliases.inCategory("power", original)));
            assertEquals(ALL, ids(TitleAliases.inCategory("power", unsafe)));
            assertEquals(List.of("0007", "7", "P3", "case1", "case2"), ids(unsafe));
            System.out.println("PASS gap control: " + original + " matched [split]; unchecked synonyms "
                    + ids(TitleAliases.inCategory("power", unsafe)) + "; without category " + ids(unsafe));
        }
        service.publish(1, RULE, CHECKS);
        for (var text : List.of(separated, "快充移动-电源套装", "，", "", "一 二 三 四 五 六 七")) {
            assertThrows(IllegalArgumentException.class, () -> power(text), text);
        }
        assertEquals(ALL, power(A));
        System.out.println("PASS gap rejected before expansion; ordinary continuous phrase still matched");
    }

    @Test
    void keepsGoodRulesAndWithdrawsWithoutReindexing() throws Exception {
        service.publish(1, RULE, CHECKS);
        service.publish(1, RULE, CHECKS);
        var saved = service.title("power", B);
        assertEquals(1, saved.version());
        assertThrows(IllegalArgumentException.class,
                () -> service.publish(1, "充电宝,移动电源", Map.of(A, Set.of("0007", "7"))));
        assertEquals(ALL, power(A));
        for (var invalid : List.of("", "充电宝,,移动电源", "PowerBank,powerbank", "充电宝=>移动电源")) {
            assertThrows(IllegalArgumentException.class, () -> service.publish(2, invalid, CHECKS));
        }
        assertThrows(IllegalArgumentException.class, () -> service.publish(2, RULE, Map.of()));

        // A truncated inspection of top two would accept this incomplete expected set.
        var top = searcher.search(saved.query(), 2).scoreDocs;
        var fields = searcher.storedFields();
        var incomplete = Set.of(fields.document(top[0].doc).get("sku"), fields.document(top[1].doc).get("sku"));
        assertThrows(IllegalArgumentException.class, () -> service.publish(2, RULE, Map.of(B, incomplete)));
        System.out.println("PASS exact acceptance: two expected, a third hit stopped publication");
        var bad = assertThrows(IllegalArgumentException.class,
                () -> service.publish(2, "充电宝,移动电源,充电器", CHECKS));
        assertEquals("catalog check failed", bad.getMessage());
        assertEquals(1, service.title("power", B).version());
        assertEquals(ALL, power(B));
        assertThrows(IllegalArgumentException.class, () -> service.disable(1));
        assertThrows(IllegalArgumentException.class, () -> service.disable(3));
        service.disable(2);
        service.disable(2);
        assertThrows(IllegalArgumentException.class, () -> service.publish(1, RULE, CHECKS));
        assertEquals(ALL, ids(saved.query()));
        assertEquals(List.of("7"), power(B));
        assertEquals(2, service.title("power", B).version());
        assertTrue(reader.isCurrent());
        System.out.println("PASS invalid and wrong-meaning rules retained v1; old plan " + ids(saved.query())
                + ", disabled v2 " + power(B));
    }

    @Test
    void onlyOneWriterCanClaimAVersion() throws Exception {
        var barrier = new CyclicBarrier(2);
        try (var pool = Executors.newFixedThreadPool(2)) {
            var full = pool.submit(() -> attempt(barrier, RULE, CHECKS));
            var pair = pool.submit(() -> attempt(barrier, "充电宝,移动电源", Map.of(A, Set.of("0007", "7"))));
            boolean fullWon = full.get(10, TimeUnit.SECONDS);
            assertNotEquals(fullWon, pair.get(10, TimeUnit.SECONDS));
            assertEquals(fullWon ? ALL : List.of("0007", "7"), power(A));
            assertEquals(1, service.title("power", A).version());
        }
        System.out.println("PASS competing v1 publications: one winner, one conflict; complete winning results");
    }

    private boolean attempt(CyclicBarrier barrier, String rule, Map<String, Set<String>> checks) throws Exception {
        barrier.await(5, TimeUnit.SECONDS);
        try {
            service.publish(1, rule, checks);
            return true;
        } catch (IllegalArgumentException conflict) {
            assertTrue(conflict.getMessage().contains("version"));
            return false;
        }
    }
}
