package io.github.middlewarelab.roaringaudience;

import org.junit.jupiter.api.Test;
import org.roaringbitmap.RoaringBitmap;

import java.io.BufferedReader;
import java.io.IOException;
import java.io.StringReader;
import java.util.ArrayList;
import java.util.List;

import static org.junit.jupiter.api.Assertions.*;

class ReturnAudienceTest {
    @Test
    void truncationDropsAnEligibleMemberAndCanInventConsent() throws IOException {
        int truncated = (int) 4294967308L;
        assertEquals(12, truncated);
        assertEquals(0, RoaringBitmap.andNot(RoaringBitmap.bitmapOf(12),
                RoaringBitmap.bitmapOf(truncated)).getCardinality());
        assertEquals(1, RoaringBitmap.and(RoaringBitmap.bitmapOf(12),
                RoaringBitmap.bitmapOf(truncated)).getCardinality());
        var ids = new ArrayList<String>();
        var rows = "18446744073709551615\t1\t1\t0\t0\t0\n"
                + "4294967308\t1\t1\t1\t0\t0\n"
                + "12\t1\t1\t0\t0\t0\n"
                + "9223372036854775808\t1\t1\t0\t0\t0\n";
        ReturnAudience.select(new BufferedReader(new StringReader(rows)), ids::add);
        assertEquals(List.of("12", "9223372036854775808", "18446744073709551615"), ids);
        ids.clear();
        ReturnAudience.select(new BufferedReader(new StringReader(
                "12\t1\t0\t0\t0\t0\n4294967308\t0\t1\t0\t0\t0\n")), ids::add);
        assertTrue(ids.isEmpty());
        System.out.println("PASS truncation control: 12 lost to refund or falsely matched consent; uint64 kept identities");
    }

    @Test
    void invalidLastRecordProducesNoPartialList() {
        for (String bad : List.of("17", "-1", "012", "0", "18446744073709551616", "12\t1", "12\t?\t0\t0\t0\t0")) {
            var ids = new ArrayList<String>();
            String tail = bad.contains("\t") ? bad : bad + "\t1\t1\t0\t0\t0";
            var rows = new BufferedReader(new StringReader("17\t1\t1\t0\t0\t0\n" + tail));
            assertThrows(IllegalArgumentException.class, () -> ReturnAudience.select(rows, ids::add));
            assertTrue(ids.isEmpty());
        }
    }

    @Test
    void reconcileBeforeEmittingAnyMember() throws IOException {
        var a = "12\t1\t1\t0\t0\t0\n";
        var b = "18446744073709551615\t1\t1\t0\t0\t0\n";
        var other = "4294967308\t1\t1\t0\t0\t0\n";
        var approval = "18446744073709551615\n12\n";
        var ids = new ArrayList<String>();
        ReturnAudience.select(reader(a + other), ids::add);
        assertEquals(List.of("12", "4294967308"), ids);
        ids.clear();
        for (String rows : List.of(a, a + other, a + b + other, "")) {
            assertThrows(IllegalArgumentException.class,
                    () -> ReturnAudience.select(reader(rows), reader(approval), ids::add));
            assertTrue(ids.isEmpty());
        }
        for (String bad : List.of("12\n12\n", "", approval + "012\n")) {
            assertThrows(IllegalArgumentException.class,
                    () -> ReturnAudience.select(reader(a + b), reader(bad), ids::add));
            assertTrue(ids.isEmpty());
        }
        for (String rows : List.of(b + a, a + b)) {
            ReturnAudience.select(reader(rows), reader(approval), ids::add);
            assertEquals(List.of("12", "18446744073709551615"), ids);
            ids.clear();
        }
        ReturnAudience.select(reader("12\t1\t0\t0\t0\t0\n"), reader(""), ids::add);
        assertTrue(ids.isEmpty());
    }

    @Test
    void unchangedCandidatesCanHideChangedQualifications() throws IOException {
        String eligible = "12\t1\t1\t0\t0\t0\n";
        String excluded = "4294967308\t1\t1\t1\t0\t0\n";
        String zero = "18446744073709551615\t0\t0\t0\t0\t0\n";
        String frozen = eligible + excluded + zero;
        var ids = new ArrayList<String>();
        for (String other : List.of("4294967308\t1\t0\t1\t0\t0\n",
                "4294967308\t1\t1\t0\t1\t0\n", "4294967308\t0\t1\t1\t0\t1\n")) {
            String changed = eligible + other + zero;
            ReturnAudience.select(reader(changed), reader("12\n"), ids::add);
            assertEquals(List.of("12"), ids);
            ids.clear();
            var failure = assertThrows(IllegalArgumentException.class, () ->
                    ReturnAudience.select(reader(changed), reader("12\n"), reader(frozen), ids::add));
            assertTrue(failure.getMessage().startsWith("qualification changed"));
            assertTrue(ids.isEmpty());
        }
        for (String invalid : List.of(eligible + excluded, frozen + zero, frozen + "99\t0\t0\t0\t0\t0\n")) {
            assertThrows(IllegalArgumentException.class, () ->
                    ReturnAudience.select(reader(invalid), reader("12\n"), reader(frozen), ids::add));
            assertThrows(IllegalArgumentException.class, () ->
                    ReturnAudience.select(reader(frozen), reader("12\n"), reader(invalid), ids::add));
            assertTrue(ids.isEmpty());
        }
        assertThrows(IllegalArgumentException.class, () ->
                ReturnAudience.select(reader(frozen), reader("13\n"), reader(frozen), ids::add));
        assertTrue(ids.isEmpty());
        for (String valid : List.of(zero + eligible + excluded, frozen)) {
            ReturnAudience.select(reader(valid), reader("12\n"), reader(frozen), ids::add);
            assertEquals(List.of("12"), ids);
            ids.clear();
        }
    }

    private static BufferedReader reader(String value) {
        return new BufferedReader(new StringReader(value));
    }
}
