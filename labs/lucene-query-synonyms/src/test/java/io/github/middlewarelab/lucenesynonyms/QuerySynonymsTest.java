package io.github.middlewarelab.lucenesynonyms;

import org.apache.lucene.analysis.Analyzer;
import org.apache.lucene.analysis.LowerCaseFilter;
import org.apache.lucene.analysis.standard.StandardAnalyzer;
import org.apache.lucene.analysis.standard.StandardTokenizer;
import org.apache.lucene.analysis.synonym.SolrSynonymParser;
import org.apache.lucene.analysis.synonym.SynonymGraphFilter;
import org.apache.lucene.analysis.synonym.SynonymMap;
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
import org.apache.lucene.util.Version;
import org.junit.jupiter.api.Test;

import java.io.IOException;
import java.io.InputStreamReader;
import java.util.ArrayList;
import java.util.List;
import java.util.Objects;

import static java.nio.charset.StandardCharsets.UTF_8;
import static org.junit.jupiter.api.Assertions.assertEquals;

class QuerySynonymsTest {
    private static final String TITLE = "title";

    @Test
    void expandsEitherPhraseAtQueryTimeWithoutMatchingAnInterruptedPhrase() throws Exception {
        try (var directory = new ByteBuffersDirectory(); var plain = new StandardAnalyzer()) {
            try (var writer = new IndexWriter(directory, new IndexWriterConfig(plain))) {
                writer.addDocument(product("usb-c", "USB C Charger"));
                writer.addDocument(product("type-c", "Type C Charger"));
                writer.addDocument(product("type-fast-c", "Type Fast C Charger"));
            }

            var synonyms = loadSynonyms(plain);
            try (var reader = DirectoryReader.open(directory); var expanded = queryAnalyzer(synonyms)) {
                var searcher = new IndexSearcher(reader);
                var usbPlain = productIds(searcher, phrase(plain, "USB C charger"));
                var typePlain = productIds(searcher, phrase(plain, "type c charger"));
                assertEquals(List.of("usb-c"), usbPlain);
                assertEquals(List.of("type-c"), typePlain);
                assertEquals(List.of("type-fast-c"),
                        productIds(searcher, phrase(plain, "type fast c charger")));

                var expandedQuery = phrase(expanded, "USB C charger");
                var usbExpanded = productIds(searcher, expandedQuery);
                var typeExpanded = productIds(searcher, phrase(expanded, "type c charger"));
                assertEquals(List.of("type-c", "usb-c"), usbExpanded);
                assertEquals(List.of("type-c", "usb-c"), typeExpanded);

                System.out.printf("Lucene %s, same index of %d products%n", Version.LATEST, reader.numDocs());
                System.out.printf("Ordinary phrase queries: usb c=%s, type c=%s%n", usbPlain, typePlain);
                System.out.printf("Expanded phrase queries: usb c=%s, type c=%s%n", usbExpanded, typeExpanded);
                System.out.printf("Expanded query: %s%n", expandedQuery);
            }
        }
    }

    private static SynonymMap loadSynonyms(Analyzer analysis) throws Exception {
        var parser = new SolrSynonymParser(true, true, analysis);
        try (var rules = new InputStreamReader(Objects.requireNonNull(
                QuerySynonymsTest.class.getResourceAsStream("/synonyms.txt"), "missing synonym rules"), UTF_8)) {
            parser.parse(rules);
        }
        return parser.build();
    }

    private static Analyzer queryAnalyzer(SynonymMap synonyms) {
        return new Analyzer() {
            @Override
            protected TokenStreamComponents createComponents(String fieldName) {
                var tokenizer = new StandardTokenizer();
                var lowerCase = new LowerCaseFilter(tokenizer);
                return new TokenStreamComponents(tokenizer, new SynonymGraphFilter(lowerCase, synonyms, false));
            }
        };
    }

    private static Query phrase(Analyzer analysis, String text) {
        return new QueryBuilder(analysis).createPhraseQuery(TITLE, text, 0);
    }

    private static Document product(String id, String title) {
        var document = new Document();
        document.add(new StringField("id", id, Field.Store.YES));
        document.add(new TextField(TITLE, title, Field.Store.NO));
        return document;
    }

    private static List<String> productIds(IndexSearcher searcher, Query query) throws IOException {
        var ids = new ArrayList<String>();
        var stored = searcher.storedFields();
        for (var hit : searcher.search(query, 10).scoreDocs) {
            ids.add(stored.document(hit.doc).get("id"));
        }
        ids.sort(String::compareTo);
        return ids;
    }
}
