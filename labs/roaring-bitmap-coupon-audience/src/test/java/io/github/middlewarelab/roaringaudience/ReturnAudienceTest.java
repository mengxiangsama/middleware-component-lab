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
}
