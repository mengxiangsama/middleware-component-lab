package io.github.middlewarelab.lucene;

import java.io.IOException;
import java.nio.file.Path;

import org.apache.lucene.analysis.standard.StandardAnalyzer;
import org.apache.lucene.document.Document;
import org.apache.lucene.document.Field;
import org.apache.lucene.document.StoredField;
import org.apache.lucene.document.StringField;
import org.apache.lucene.index.DirectoryReader;
import org.apache.lucene.index.IndexWriter;
import org.apache.lucene.index.IndexWriterConfig;
import org.apache.lucene.index.Term;
import org.apache.lucene.search.IndexSearcher;
import org.apache.lucene.search.SearcherFactory;
import org.apache.lucene.search.SearcherManager;
import org.apache.lucene.search.TermQuery;
import org.apache.lucene.store.FSDirectory;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;

import static org.junit.jupiter.api.Assertions.assertEquals;

class InventoryRefreshTest {
    private static final Term SKU = new Term("sku", "SKU-42");

    @Test
    void refreshAndCommitChangeDifferentViewsOfTheSameSku(@TempDir Path indexPath) throws IOException {
        try (var directory = FSDirectory.open(indexPath);
             var analyzer = new StandardAnalyzer();
             var writer = new IndexWriter(directory, new IndexWriterConfig(analyzer).setCommitOnClose(false))) {
            writer.addDocument(stockDocument(7));
            writer.commit();

            try (var manager = new SearcherManager(writer, new SearcherFactory())) {
                var held = manager.acquire();
                try {
                    expectStock("initial acquired searcher", held, 7);
                    writer.updateDocument(SKU, stockDocument(3));
                    manager.maybeRefreshBlocking();

                    var refreshed = manager.acquire();
                    try {
                        expectStock("refreshed searcher before commit", refreshed, 3);
                    } finally {
                        manager.release(refreshed);
                    }
                    expectStock("held searcher after refresh", held, 7);

                    try (var reader = DirectoryReader.open(directory)) {
                        expectStock("new directory reader before commit", new IndexSearcher(reader), 7);
                    }
                    writer.commit();
                    try (var reader = DirectoryReader.open(directory)) {
                        expectStock("new directory reader after commit", new IndexSearcher(reader), 3);
                    }
                    expectStock("held searcher after commit", held, 7);
                } finally {
                    manager.release(held);
                }
            }
        }
    }

    private static Document stockDocument(int quantity) {
        var document = new Document();
        document.add(new StringField(SKU.field(), SKU.text(), Field.Store.YES));
        document.add(new StoredField("stock", quantity));
        return document;
    }

    private static void expectStock(String view, IndexSearcher searcher, int expected) throws IOException {
        var hits = searcher.search(new TermQuery(SKU), 2);
        assertEquals(1, hits.totalHits.value, view + " must have exactly one matching SKU");
        var document = searcher.storedFields().document(hits.scoreDocs[0].doc);
        assertEquals(SKU.text(), document.get(SKU.field()), view);
        int stock = document.getField("stock").numericValue().intValue();
        assertEquals(expected, stock, view);
        System.out.printf("%s: %s hits=%d stock=%d%n", view, SKU.text(), hits.totalHits.value, stock);
    }
}
