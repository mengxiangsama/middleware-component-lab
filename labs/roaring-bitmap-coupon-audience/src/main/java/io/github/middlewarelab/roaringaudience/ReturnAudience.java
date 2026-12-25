package io.github.middlewarelab.roaringaudience;

import java.io.BufferedReader;
import java.io.IOException;
import java.io.InputStreamReader;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.function.Consumer;
import org.roaringbitmap.longlong.Roaring64NavigableMap;

import static java.nio.charset.StandardCharsets.UTF_8;

/** A single tenant/campaign snapshot. Each row is one member and five 0/1 flags. */
public final class ReturnAudience {
    private ReturnAudience() {}

    private static long member(String text) {
        long id = Long.parseUnsignedLong(text);
        if (id == 0 || !Long.toUnsignedString(id).equals(text)) {
            throw new IllegalArgumentException("expected a canonical positive member ID");
        }
        return id;
    }

    static void select(BufferedReader rows, Consumer<String> output) throws IOException {
        select(rows, null, output);
    }

    static void select(BufferedReader rows, BufferedReader approved, Consumer<String> output)
            throws IOException {
        var seen = new Roaring64NavigableMap(false);
        var returning = new Roaring64NavigableMap(false);
        var consented = new Roaring64NavigableMap(false);
        var excluded = new Roaring64NavigableMap(false);
        for (String row; (row = rows.readLine()) != null;) {
            String[] fields = row.split("\t", -1);
            if (fields.length != 6) throw new IllegalArgumentException("expected six columns");
            long id = member(fields[0]);
            if (seen.contains(id)) throw new IllegalArgumentException("duplicate member in snapshot");
            seen.addLong(id);
            for (int i = 1; i < fields.length; ++i) {
                if (!fields[i].equals("0") && !fields[i].equals("1")) {
                    throw new IllegalArgumentException("unknown qualification flag");
                }
            }
            if (fields[1].equals("1")) returning.addLong(id);
            if (fields[2].equals("1")) consented.addLong(id);
            if (fields[3].equals("1") || fields[4].equals("1") || fields[5].equals("1")) {
                excluded.addLong(id);
            }
        }
        returning.and(consented);
        returning.andNot(excluded);
        if (approved != null) {
            var checked = new Roaring64NavigableMap(false);
            for (String line; (line = approved.readLine()) != null;) {
                long id = member(line);
                if (checked.contains(id)) throw new IllegalArgumentException("duplicate approval");
                if (!returning.contains(id)) throw new IllegalArgumentException("missing approved member");
                checked.addLong(id);
            }
            if (checked.getLongCardinality() != returning.getLongCardinality()) {
                throw new IllegalArgumentException("unexpected candidate");
            }
        }
        var selected = returning.getLongIterator();
        while (selected.hasNext()) output.accept(Long.toUnsignedString(selected.next()));
    }

    public static void main(String[] args) throws IOException {
        try (var rows = new BufferedReader(new InputStreamReader(System.in, UTF_8))) {
            if (args.length == 0) {
                select(rows, System.out::println);
            } else if (args.length == 2 && "--approved".equals(args[0])) {
                try (var approved = Files.newBufferedReader(Path.of(args[1]), UTF_8)) {
                    select(rows, approved, System.out::println);
                }
            } else {
                throw new IllegalArgumentException("usage: ReturnAudience [--approved FILE]");
            }
            if (System.out.checkError()) throw new IOException("candidate output failed");
        }
    }
}
