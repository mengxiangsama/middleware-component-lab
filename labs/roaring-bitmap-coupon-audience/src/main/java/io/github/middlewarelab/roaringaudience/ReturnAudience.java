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
        select(rows, approved, null, output);
    }

    private static String[] parse(String row) {
        String[] fields = row.split("\t", -1);
        if (fields.length != 6) throw new IllegalArgumentException("expected six columns");
        for (int i = 1; i < fields.length; ++i) {
            if (!fields[i].equals("0") && !fields[i].equals("1")) {
                throw new IllegalArgumentException("unknown qualification flag");
            }
        }
        return fields;
    }

    // Column zero tracks presence, including members with all five flags clear.
    private static final class Frozen {
        final Roaring64NavigableMap[] columns = new Roaring64NavigableMap[6];

        Frozen(BufferedReader input) throws IOException {
            for (int i = 0; i < columns.length; ++i) columns[i] = new Roaring64NavigableMap(false);
            for (String row; (row = input.readLine()) != null;) {
                var fields = parse(row);
                long id = member(fields[0]);
                if (columns[0].contains(id)) throw new IllegalArgumentException("duplicate frozen member");
                columns[0].addLong(id);
                for (int i = 1; i < columns.length; ++i) {
                    if (fields[i].equals("1")) columns[i].addLong(id);
                }
            }
        }

        void check(long id, String[] fields) {
            if (!columns[0].contains(id)) throw new IllegalArgumentException("unexpected member");
            for (int i = 1; i < columns.length; ++i) {
                if (columns[i].contains(id) != fields[i].equals("1")) {
                    throw new IllegalArgumentException("qualification changed at column " + (i + 1));
                }
            }
        }
    }

    static void select(BufferedReader rows, BufferedReader approved, BufferedReader frozen,
                       Consumer<String> output) throws IOException {
        var baseline = frozen == null ? null : new Frozen(frozen);
        var seen = new Roaring64NavigableMap(false);
        var returning = new Roaring64NavigableMap(false);
        var consented = new Roaring64NavigableMap(false);
        var excluded = new Roaring64NavigableMap(false);
        for (String row; (row = rows.readLine()) != null;) {
            var fields = parse(row);
            long id = member(fields[0]);
            if (seen.contains(id)) throw new IllegalArgumentException("duplicate member in snapshot");
            seen.addLong(id);
            if (baseline != null) baseline.check(id, fields);
            if (fields[1].equals("1")) returning.addLong(id);
            if (fields[2].equals("1")) consented.addLong(id);
            if (fields[3].equals("1") || fields[4].equals("1") || fields[5].equals("1")) {
                excluded.addLong(id);
            }
        }
        if (baseline != null && baseline.columns[0].getLongCardinality() != seen.getLongCardinality()) {
            throw new IllegalArgumentException("missing frozen member");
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
            } else if (args.length == 4 && "--approved".equals(args[0]) && "--frozen".equals(args[2])) {
                try (var approved = Files.newBufferedReader(Path.of(args[1]), UTF_8);
                     var frozen = Files.newBufferedReader(Path.of(args[3]), UTF_8)) {
                    select(rows, approved, frozen, System.out::println);
                }
            } else {
                throw new IllegalArgumentException("usage: ReturnAudience [--approved FILE [--frozen TSV]]");
            }
            if (System.out.checkError()) throw new IOException("candidate output failed");
        }
    }
}
