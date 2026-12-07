import org.apache.lucene.analysis.standard.StandardAnalyzer;
import org.apache.lucene.document.Document;
import org.apache.lucene.document.Field;
import org.apache.lucene.document.TextField;
import org.apache.lucene.index.DirectoryReader;
import org.apache.lucene.index.IndexWriter;
import org.apache.lucene.index.IndexWriterConfig;
import org.apache.lucene.index.Term;
import org.apache.lucene.search.IndexSearcher;
import org.apache.lucene.search.TermQuery;
import org.apache.lucene.search.TotalHits;
import org.apache.lucene.store.ByteBuffersDirectory;

class Verify {
    public static void main(String[] args) throws Exception {
        try (var directory = new ByteBuffersDirectory();
             var analyzer = new StandardAnalyzer();
             var writer = new IndexWriter(directory, new IndexWriterConfig(analyzer))) {
            for (int i = 0; i < 2400; i++) {
                var doc = new Document();
                String text = i >= 2205 ? "shelf" : (i < 10 ? "scanner" :
                    "scanner box carry dock west warehouse shipping supplies large product line item accessory");
                doc.add(new TextField("title", text, Field.Store.NO));
                writer.addDocument(doc);
            }
            writer.commit();
            try (var reader = DirectoryReader.open(directory)) {
                var searcher = new IndexSearcher(reader);
                var query = new TermQuery(new Term("title", "scanner"));
                var page = searcher.search(query, 5);
                var hint = page.totalHits;
                int exact = searcher.count(query);
                if (page.scoreDocs.length != 5 || exact != 2205 ||
                    hint.relation() != TotalHits.Relation.GREATER_THAN_OR_EQUAL_TO ||
                    hint.value() >= exact || hint.value() < page.scoreDocs.length) {
                    throw new AssertionError(hint + " / exact=" + exact);
                }
                var small = searcher.search(new TermQuery(new Term("title", "shelf")), 5).totalHits;
                if (small.relation() != TotalHits.Relation.EQUAL_TO || small.value() != 195) {
                    throw new AssertionError(small);
                }
                System.out.println("page=5; at least " + hint.value() + " scanner hits; same reader count=" + exact);
                System.out.println("small shelf result relation=EQUAL_TO, count=195");
            }
        }
    }
}
