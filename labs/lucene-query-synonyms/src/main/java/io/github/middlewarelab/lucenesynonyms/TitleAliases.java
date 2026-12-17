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
import java.util.HashSet;
import java.util.List;
import java.util.Map;
import java.util.Set;

/** One approved alias group for one category on a caller-owned, fixed catalog reader. */
public final class TitleAliases {
    private record Rules(long version, String line, SynonymMap map) {}
    public record Plan(long version, Query query) {}

    private final IndexSearcher catalog;
    private final String category;
    private volatile Rules live = new Rules(0, null, null);

    public TitleAliases(IndexSearcher catalog, String category) {
        if (category.isBlank()) throw new IllegalArgumentException("missing category");
        this.catalog = catalog;
        this.category = category;
    }

    public Plan title(String selected, String text) throws IOException {
        return plan(live, selected, text);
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

    // Sample policy: one comma-separated equivalence group, two or three spellings.
    static SynonymMap parse(String line) throws IOException, ParseException {
        if (line == null || !line.matches("[\\p{L}\\p{N}]+(,[\\p{L}\\p{N}]+){1,2}")) {
            throw new IllegalArgumentException("expected one alias group");
        }
        try (var plain = new SmartChineseAnalyzer()) {
            var seen = new HashSet<List<String>>();
            for (var word : line.split(",")) {
                if (!seen.add(checkTerms(plain, word))) {
                    throw new IllegalArgumentException("duplicate after analysis");
                }
            }
            var parser = new SolrSynonymParser(true, true, plain);
            parser.parse(new StringReader(line));
            return parser.build();
        }
    }

    private boolean next(long version, String line) {
        if (version == live.version() && java.util.Objects.equals(line, live.line())) return false;
        if (version != Math.incrementExact(live.version())) {
            throw new IllegalArgumentException("stale, conflicting or skipped version");
        }
        return true;
    }

    // Serialize writers only. Verify against the same reader before making a rule visible.
    public synchronized void publish(long version, String line, Map<String, Set<String>> expected)
            throws IOException, ParseException {
        if (line == null) throw new IllegalArgumentException("use disable to withdraw a rule");
        if (!next(version, line)) return;
        if (expected.isEmpty()) throw new IllegalArgumentException("missing checks");
        var candidate = new Rules(version, line, parse(line));
        for (var check : expected.entrySet()) {
            var query = plan(candidate, category, check.getKey()).query();
            var wanted = check.getValue();
            // One extra hit detects over-recall even when all wanted SKUs rank first.
            var hits = catalog.search(query, wanted.size() + 1).scoreDocs;
            var found = new HashSet<String>();
            var fields = catalog.storedFields();
            for (var hit : hits) found.add(fields.document(hit.doc).get("sku"));
            if (hits.length != wanted.size() || !found.equals(wanted)) {
                throw new IllegalArgumentException("catalog check failed");
            }
        }
        live = candidate;
    }

    public synchronized void disable(long version) {
        if (next(version, null)) live = new Rules(version, null, null);
    }
}
