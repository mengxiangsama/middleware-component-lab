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
import org.apache.lucene.search.TermQuery;
import org.apache.lucene.store.Directory;
import org.apache.lucene.store.FSDirectory;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;

import static org.junit.jupiter.api.Assertions.assertEquals;

class StockVersionTest {
    private static final Term SKU = new Term("sku", "SKU-42");

    record Snapshot(long version, boolean listed, int units) {
        Snapshot {
            if (version < 1 || units < 0) throw new IllegalArgumentException();
        }

        Document document() {
            var doc = new Document();
            doc.add(new StringField("sku", SKU.text(), Field.Store.YES));
            doc.add(new StoredField("version", version));
            doc.add(new StoredField("units", units));
            doc.add(new StringField("listed", Boolean.toString(listed), Field.Store.YES));
            return doc;
        }
    }

    static Snapshot committed(Directory directory) throws IOException {
        try (var reader = DirectoryReader.open(directory)) {
            var searcher = new IndexSearcher(reader);
            var matches = searcher.search(new TermQuery(SKU), 2).scoreDocs;
            if (matches.length == 0) return null;
            if (matches.length != 1) throw new IllegalStateException("duplicate SKU");
            var doc = searcher.storedFields().document(matches[0].doc);
            return new Snapshot(doc.getField("version").numericValue().longValue(),
                    Boolean.parseBoolean(doc.get("listed")), doc.getField("units").numericValue().intValue());
        }
    }

    // One serial consumer, no other writes. Stop and reopen on any I/O failure.
    static String apply(IndexWriter writer, Snapshot incoming) throws IOException {
        var current = committed(writer.getDirectory());
        if (current == null) return "reload";
        if (incoming.version() < current.version()) return "stale";
        if (incoming.version() == current.version()) {
            return incoming.equals(current) ? "replay" : "conflict";
        }
        writer.updateDocument(SKU, incoming.document());
        writer.commit();
        return "applied";
    }

    static int visible(Directory directory) throws IOException {
        try (var reader = DirectoryReader.open(directory)) {
            return new IndexSearcher(reader).count(new TermQuery(new Term("listed", "true")));
        }
    }

    @Test
    void delistingSurvivesReopenAndLateDelivery(@TempDir Path path) throws IOException {
        var old = new Snapshot(10, true, 7);
        var removed = new Snapshot(11, false, 3);
        try (var directory = FSDirectory.open(path);
             var analyzer = new StandardAnalyzer();
             var writer = new IndexWriter(directory, new IndexWriterConfig(analyzer).setCommitOnClose(false))) {
            writer.commit();
            assertEquals("reload", apply(writer, old));
            assertEquals(0, visible(directory));
            writer.addDocument(old.document()); // Authoritative bootstrap only.
            writer.commit();
            assertEquals(1, visible(directory));
            assertEquals("applied", apply(writer, removed));
            assertEquals(0, visible(directory));
        }

        try (var directory = FSDirectory.open(path);
             var analyzer = new StandardAnalyzer();
             var writer = new IndexWriter(directory, new IndexWriterConfig(analyzer).setCommitOnClose(false))) {
            assertEquals("stale", apply(writer, old));
            assertEquals("replay", apply(writer, removed));
            assertEquals("conflict", apply(writer, new Snapshot(11, true, 3)));
            assertEquals("conflict", apply(writer, new Snapshot(11, false, 8)));
            assertEquals(removed, committed(directory));
            assertEquals(0, visible(directory));
            System.out.println("reopen: stale replay conflict conflict; version=11 units=3 visible=0");
            var relisted = new Snapshot(12, true, 5);
            assertEquals("applied", apply(writer, relisted));
            assertEquals(relisted, committed(directory));
            assertEquals(1, visible(directory));
            System.out.println("relisted: version=12 units=5 visible=1");
        }
    }
}
