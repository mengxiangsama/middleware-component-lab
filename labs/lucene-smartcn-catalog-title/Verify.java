import java.io.IOException;
import java.util.*;
import org.apache.lucene.analysis.Analyzer;
import org.apache.lucene.analysis.cn.smart.SmartChineseAnalyzer;
import org.apache.lucene.analysis.standard.StandardAnalyzer;
import org.apache.lucene.analysis.tokenattributes.CharTermAttribute;
import org.apache.lucene.document.*;
import org.apache.lucene.index.*;
import org.apache.lucene.search.*;
import org.apache.lucene.store.*;
import org.apache.lucene.util.QueryBuilder;

class Verify {
    static List<String> tokens(Analyzer analyzer, String text) throws IOException {
        var result = new ArrayList<String>();
        try (var ts = analyzer.tokenStream("title", text)) {
            var term = ts.addAttribute(CharTermAttribute.class);
            ts.reset();
            while (ts.incrementToken()) result.add(term.toString());
            ts.end();
        }
        return result;
    }

    static void add(IndexWriter writer, String sku, String title) throws IOException {
        var doc = new Document();
        doc.add(new StringField("sku", sku, Field.Store.YES));
        doc.add(new TextField("title", title, Field.Store.NO));
        writer.addDocument(doc);
    }

    static Set<String> matches(IndexSearcher search, Query query) throws IOException {
        if (query == null) return Set.of();
        var ids = new TreeSet<String>();
        var stored = search.getIndexReader().storedFields();
        for (var hit : search.search(query, Math.max(1, search.getIndexReader().numDocs())).scoreDocs) {
            check(ids.add(stored.document(hit.doc).get("sku")), "duplicate SKU hit");
        }
        return ids;
    }

    static void check(boolean flag, String explanation) {
        if (!flag) throw new AssertionError(explanation);
    }

    public static void main(String[] args) throws Exception {
        try (var chinese = new SmartChineseAnalyzer(); var standard = new StandardAnalyzer();
             var directory = new ByteBuffersDirectory()) {
            var queryText = "苹果手机";
            var smartTokens = tokens(chinese, queryText);
            var stdTokens = tokens(standard, queryText);
            System.out.println("SmartCN=" + smartTokens + "; standard=" + stdTokens);
            check(smartTokens.equals(List.of("苹果", "手机")), "fixture tokenization changed");
            check(stdTokens.equals(List.of("苹", "果", "手", "机")), "unexpected single-character tokens");
            try (var writer = new IndexWriter(directory, new IndexWriterConfig(chinese))) {
                add(writer, "000123-1", "苹果手机 保护套");
                add(writer, "000123-2", "三星手机 保护套");
                add(writer, "000123-3", "苹果 数据线");
            }
            try (var reader = DirectoryReader.open(directory)) {
                var search = new IndexSearcher(reader);
                var matched = matches(search, new QueryBuilder(chinese).createPhraseQuery("title", queryText));
                var mismatched = matches(search, new QueryBuilder(standard).createPhraseQuery("title", queryText));
                check(matched.equals(Set.of("000123-1")), "aligned analyzer: " + matched);
                check(mismatched.isEmpty(), "mismatched analyzer: " + mismatched);
                check(matches(search, new TermQuery(new Term("sku", "000123-1"))).equals(matched), "exact SKU");
                check(matches(search, new TermQuery(new Term("sku", "123-1"))).isEmpty(), "wrong SKU");
                System.out.println("aligned phrase=" + matched + "; mismatched phrase=" + mismatched
                                   + "; exact SKU kept leading zeros and suffix");
            }
        }
    }
}
