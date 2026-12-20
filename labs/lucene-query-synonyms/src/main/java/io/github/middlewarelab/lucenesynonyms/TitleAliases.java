package io.github.middlewarelab.lucenesynonyms;

import org.apache.lucene.analysis.Analyzer;
import org.apache.lucene.analysis.AnalyzerWrapper;
import org.apache.lucene.analysis.cn.smart.SmartChineseAnalyzer;
import org.apache.lucene.analysis.synonym.SolrSynonymParser;
import org.apache.lucene.analysis.synonym.SynonymGraphFilter;
import org.apache.lucene.analysis.synonym.SynonymMap;
import org.apache.lucene.analysis.tokenattributes.CharTermAttribute;
import org.apache.lucene.analysis.tokenattributes.PositionIncrementAttribute;
import org.apache.lucene.index.Term;
import org.apache.lucene.search.BooleanClause;
import org.apache.lucene.search.BooleanQuery;
import org.apache.lucene.search.IndexSearcher;
import org.apache.lucene.search.Query;
import org.apache.lucene.search.TermQuery;
import org.apache.lucene.util.QueryBuilder;

import java.io.IOException;
import java.io.StringReader;
import java.text.ParseException;
import java.util.ArrayList;
import java.util.Collections;
import java.util.HashMap;
import java.util.HashSet;
import java.util.List;
import java.util.Map;
import java.util.Objects;
import java.util.Set;

/** Approved query aliases for one category on a caller-owned, fixed catalog reader. */
public final class TitleAliases {
    private record Selection(Map<String, Map<String, Set<String>>> groups,
                             Map<String, Set<String>> controls) {}
    private record Rules(long version, List<String> lines, SynonymMap map,
                         Selection selection, Map<String, Query> selectedQueries) {
        Rules(long version, List<String> lines, SynonymMap map) {
            this(version, lines, map, null, Map.of());
        }
    }
    public record Plan(long version, Query query) {}
    public record Hits(long version, List<String> skus) {}

    private final IndexSearcher catalog;
    private final String category;
    private volatile Rules live = new Rules(0, List.of(), null);

    public TitleAliases(IndexSearcher catalog, String category) {
        if (category.isBlank()) throw new IllegalArgumentException("missing category");
        this.catalog = catalog;
        this.category = category;
    }

    public Plan title(String selected, String text) throws IOException {
        return plan(live, selected, text);
    }

    /** Plan, search and read stored SKUs on the same catalog. The caller owns its lifetime. */
    public Hits searchTitle(String selected, String text, int limit) throws IOException {
        var current = title(selected, text);
        return new Hits(current.version(), readSkus(current.query(), limit));
    }

    public Query sku(String selected, String id) {
        return inCategory(selected, new TermQuery(new Term("sku", id)));
    }

    static Query inCategory(String selected, Query query) {
        if (selected.isBlank()) throw new IllegalArgumentException("missing category");
        return new BooleanQuery.Builder()
                .add(new TermQuery(new Term("category", selected)), BooleanClause.Occur.FILTER)
                .add(query, BooleanClause.Occur.MUST).build();
    }

    private Plan plan(Rules rules, String selected, String text) throws IOException {
        // Only exact, previously validated input strings opt in. No name-only fallback.
        if (category.equals(selected)) {
            Query approved = rules.selectedQueries().get(text);
            if (approved != null) return new Plan(rules.version(), approved);
        }
        try (var plain = new SmartChineseAnalyzer()) {
            checkTerms(plain, text);
            var map = category.equals(selected) ? rules.map() : null;
            try (var expanded = map == null ? null : expand(plain, map)) {
                var phrase = new QueryBuilder(expanded == null ? plain : expanded)
                        .createPhraseQuery("title", text, 0);
                return new Plan(rules.version(), inCategory(selected, phrase));
            }
        }
    }

    // Check before expansion: matching synonym inputs can otherwise bridge a removed delimiter.
    private static List<String> checkTerms(Analyzer plain, String text) throws IOException {
        var terms = new ArrayList<String>();
        try (var stream = plain.tokenStream("title", text)) {
            var step = stream.addAttribute(PositionIncrementAttribute.class);
            var term = stream.addAttribute(CharTermAttribute.class);
            stream.reset();
            while (stream.incrementToken()) {
                if (step.getPositionIncrement() != 1) {
                    throw new IllegalArgumentException("expected a continuous phrase");
                }
                terms.add(term.toString());
                if (terms.size() > 6) throw new IllegalArgumentException("short phrases only");
            }
            stream.end();
        }
        if (terms.isEmpty()) throw new IllegalArgumentException("empty phrase");
        return terms;
    }

    static Analyzer expand(Analyzer plain, SynonymMap map) {
        return new AnalyzerWrapper(Analyzer.PER_FIELD_REUSE_STRATEGY) {
            @Override protected Analyzer getWrappedAnalyzer(String field) { return plain; }

            @Override protected TokenStreamComponents wrapComponents(String field, TokenStreamComponents c) {
                return new TokenStreamComponents(c.getSource(), new SynonymGraphFilter(c.getTokenStream(), map, false));
            }
        };
    }

    // Keep the original API strict: a raw line cannot inject another group.
    private static List<String> spellings(Analyzer plain, String line) throws IOException {
        if (line == null || !line.matches("[\\p{L}\\p{N}]+(,[\\p{L}\\p{N}]+){1,2}")) {
            throw new IllegalArgumentException("expected one alias group");
        }
        var words = List.of(line.split(","));
        var seen = new HashSet<List<String>>();
        for (var word : words) {
            if (!seen.add(checkTerms(plain, word))) {
                throw new IllegalArgumentException("duplicate after analysis");
            }
        }
        return words;
    }

    private static SynonymMap compile(Analyzer plain, String rules) throws IOException, ParseException {
        var parser = new SolrSynonymParser(true, true, plain);
        parser.parse(new StringReader(rules));
        return parser.build();
    }

    static SynonymMap parse(String line) throws IOException, ParseException {
        try (var plain = new SmartChineseAnalyzer()) {
            spellings(plain, line);
            return compile(plain, line);
        }
    }

    private boolean next(long version, List<String> lines) {
        return next(version, lines, null);
    }

    private boolean next(long version, List<String> lines, Selection selection) {
        if (version == live.version() && lines.equals(live.lines())
                && Objects.equals(selection, live.selection())) return false;
        if (version != Math.incrementExact(live.version())) {
            throw new IllegalArgumentException("stale, conflicting or skipped version");
        }
        return true;
    }

    private void verify(Rules candidate, String text, Set<String> wanted) throws IOException {
        verify(plan(candidate, category, text).query(), wanted);
    }

    private void verify(Query query, Set<String> wanted) throws IOException {
        // One extra hit detects over-recall even when all wanted SKUs rank first.
        var hits = readSkus(query, wanted.size() + 1);
        if (hits.size() != wanted.size() || !new HashSet<>(hits).equals(wanted)) {
            throw new IllegalArgumentException("catalog check failed");
        }
    }

    private List<String> readSkus(Query query, int limit) throws IOException {
        var hits = catalog.search(query, limit).scoreDocs;
        var fields = catalog.storedFields();
        var found = new ArrayList<String>(hits.length);
        for (var hit : hits) {
            String sku = fields.document(hit.doc).get("sku");
            if (sku == null) throw new IllegalArgumentException("missing stored SKU");
            found.add(sku);
        }
        return List.copyOf(found);
    }

    // Called with the publisher monitor held. Nothing becomes visible until every check passes.
    private void activate(Rules candidate, Map<String, Set<String>> checks) throws IOException {
        if (checks.isEmpty()) throw new IllegalArgumentException("missing checks");
        for (var check : checks.entrySet()) verify(candidate, check.getKey(), check.getValue());
        live = candidate;
    }

    public synchronized void publish(long version, String line, Map<String, Set<String>> expected)
            throws IOException, ParseException {
        if (line == null) throw new IllegalArgumentException("use disable to withdraw a rule");
        var lines = List.of(line);
        if (next(version, lines)) activate(new Rules(version, lines, parse(line)), expected);
    }

    /**
     * The name group also works alone. A package spelling expands only as part of
     * a name + package phrase, never as a category-wide alias for other products.
     * The prefix qualifies the acceptance sample, not the scope of the live rule.
     */
    public synchronized void publishPair(long version, String names, String packages,
                                         String previewPrefix, Set<String> expected,
                                         Map<String, Set<String>> controls) throws IOException, ParseException {
        if (names == null || packages == null) throw new IllegalArgumentException("missing alias group");
        var lines = List.of(names, packages);
        if (!next(version, lines)) return;
        if (previewPrefix == null) throw new IllegalArgumentException("use an empty string for no prefix");
        if (expected.isEmpty()) throw new IllegalArgumentException("missing positive sample");

        var pairs = new ArrayList<String>();
        SynonymMap map;
        try (var plain = new SmartChineseAnalyzer()) {
            var products = spellings(plain, names);
            var packs = spellings(plain, packages);
            // Conservative catalog policy: even partial token overlap needs manual review.
            var productTerms = new HashSet<String>();
            for (var product : products) productTerms.addAll(checkTerms(plain, product));
            for (var pack : packs) {
                if (checkTerms(plain, pack).stream().anyMatch(productTerms::contains)) {
                    throw new IllegalArgumentException("overlapping name and package terms");
                }
                for (var product : products) pairs.add(product + " " + pack);
            }
            // One filter can match the longer phrase before falling back to the bare name.
            // A second independent line for packages would also rewrite unrelated titles.
            map = compile(plain, names + "\n" + String.join(",", pairs));
        }
        var candidate = new Rules(version, lines, map);
        for (var pair : pairs) verify(candidate, (previewPrefix + " " + pair).strip(), expected);
        activate(candidate, controls);
    }

    /**
     * Replace with a single group named "default". The supplied SKUs are acceptance
     * evidence, never a substitute for searching the title index.
     */
    public void publishSelection(long version, Map<String, Set<String>> phrases,
                                              Map<String, Set<String>> controls) throws IOException {
        publishSelections(version, Collections.singletonMap("default", phrases), controls);
    }

    /**
     * Replace all independent groups for the category in one version. Group IDs, phrase
     * boundaries and controls are part of the approval. Remove a group by omitting it
     * from the next full snapshot. Use disable to remove the last group.
     */
    public synchronized void publishSelections(long version,
                                               Map<String, Map<String, Set<String>>> groups,
                                               Map<String, Set<String>> controls) throws IOException {
        if (groups == null || groups.isEmpty()) throw new IllegalArgumentException("missing groups");
        var snapshot = new HashMap<String, Map<String, Set<String>>>();
        for (var group : groups.entrySet()) {
            String id = group.getKey();
            if (id == null || id.isBlank()) throw new IllegalArgumentException("missing group ID");
            snapshot.put(id, freeze(group.getValue()));
        }
        var selection = new Selection(Map.copyOf(snapshot), freeze(controls));
        if (next(version, List.of(), selection)) installSelection(version, selection);
    }

    /** Return a separate, verified service. Serialize handoff with other writes at the caller. */
    public synchronized TitleAliases recheckSelection(IndexSearcher nextCatalog) throws IOException {
        var current = live;
        if (current.selection() == null) throw new IllegalStateException("no selection to recheck");
        var replacement = new TitleAliases(nextCatalog, category);
        replacement.installSelection(current.version(), current.selection());
        return replacement;
    }

    private void installSelection(long version, Selection selection) throws IOException {
        if (selection.controls().isEmpty()) throw new IllegalArgumentException("missing controls");
        var checks = new HashMap<>(selection.controls());
        var queries = new HashMap<String, Query>();
        var usedSkus = new HashSet<String>();
        try (var plain = new SmartChineseAnalyzer()) {
            var builder = new QueryBuilder(plain);
            for (var phrases : selection.groups().values()) {
                if (phrases.size() < 2 || phrases.size() > 9
                        || !Collections.disjoint(phrases.keySet(), checks.keySet())) {
                    throw new IllegalArgumentException("require 2-9 inputs disjoint from other groups and controls");
                }
                var alternatives = new BooleanQuery.Builder().setMinimumNumberShouldMatch(1);
                var union = new HashSet<String>();
                for (var entry : phrases.entrySet()) {
                    if (entry.getValue().isEmpty()) throw new IllegalArgumentException("missing original SKUs");
                    // Swapping two original SKUs would leave the group union unchanged.
                    checkTerms(plain, entry.getKey());
                    var phrase = builder.createPhraseQuery("title", entry.getKey(), 0);
                    verify(inCategory(category, phrase), entry.getValue());
                    alternatives.add(phrase, BooleanClause.Occur.SHOULD);
                    union.addAll(entry.getValue());
                }
                // Different literal inputs can analyze to the same title or hit the same SKU.
                if (!Collections.disjoint(usedSkus, union)) {
                    throw new IllegalArgumentException("SKU shared by independent groups");
                }
                usedSkus.addAll(union);
                var query = inCategory(category, alternatives.build());
                for (var text : phrases.keySet()) {
                    queries.put(text, query);
                    checks.put(text, union);
                }
            }
        }
        // Verify each input through the actual routing path before the single volatile write.
        activate(new Rules(version, List.of(), null, selection, Map.copyOf(queries)), checks);
    }

    private static Map<String, Set<String>> freeze(Map<String, Set<String>> input) {
        if (input == null) throw new IllegalArgumentException("missing acceptance data");
        var snapshot = new HashMap<String, Set<String>>();
        for (var entry : input.entrySet()) {
            var text = entry.getKey();
            if (text == null || text.isBlank() || entry.getValue() == null) {
                throw new IllegalArgumentException("missing query or SKU set");
            }
            snapshot.put(text, Set.copyOf(entry.getValue()));
        }
        return Map.copyOf(snapshot);
    }

    public synchronized void disable(long version) {
        if (next(version, List.of())) live = new Rules(version, List.of(), null);
    }
}
