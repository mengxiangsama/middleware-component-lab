package io.github.middlewarelab.roaringaudience;

import org.junit.jupiter.api.Test;
import org.roaringbitmap.RoaringBitmap;

import java.io.ByteArrayInputStream;
import java.io.ByteArrayOutputStream;
import java.io.DataInputStream;
import java.io.DataOutputStream;
import java.io.IOException;
import java.util.Arrays;

import static org.junit.jupiter.api.Assertions.assertArrayEquals;
import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertTrue;

class CouponAudienceTest {
    @Test
    void intersectsConsentAndRemovesAllExclusionsBeforeRoundTrippingSparseIds() throws IOException {
        int[] returningRows = {12, 12, 18, 22, 65_537, 65_537, 65_538, 131_074, 700_001, 1_500_000_001};
        int[] consentRows = {12, 18, 65_537, 65_538, 65_538, 131_074, 700_001, 1_500_000_001, 2_000_003};
        var returning = RoaringBitmap.bitmapOf(returningRows);
        var consent = RoaringBitmap.bitmapOf(consentRows);
        var refunded = RoaringBitmap.bitmapOf(18);
        var testUsers = RoaringBitmap.bitmapOf(65_538);
        var manuallyExcluded = RoaringBitmap.bitmapOf(700_001);

        assertEquals(10, returningRows.length);
        assertEquals(8, returning.getLongCardinality());
        assertEquals(9, consentRows.length);
        assertEquals(8, consent.getLongCardinality());

        var consentedReturning = RoaringBitmap.and(returning, consent);
        assertArrayEquals(new int[]{12, 18, 65_537, 65_538, 131_074, 700_001, 1_500_000_001},
                consentedReturning.toArray());

        var blocked = RoaringBitmap.or(refunded, testUsers);
        blocked.or(manuallyExcluded);
        assertArrayEquals(new int[]{18, 65_538, 700_001}, blocked.toArray());

        var audience = RoaringBitmap.andNot(consentedReturning, blocked);
        int[] expected = {12, 65_537, 131_074, 1_500_000_001};
        assertArrayEquals(expected, audience.toArray());
        assertEquals(4, audience.getLongCardinality());
        assertTrue(audience.contains(1_500_000_001));
        assertFalse(audience.contains(65_538));

        var encoded = new ByteArrayOutputStream(audience.serializedSizeInBytes());
        try (var output = new DataOutputStream(encoded)) {
            audience.serialize(output);
        }
        byte[] portableBytes = encoded.toByteArray();
        assertEquals(audience.serializedSizeInBytes(), portableBytes.length);

        var restored = new RoaringBitmap();
        try (var input = new DataInputStream(new ByteArrayInputStream(portableBytes))) {
            restored.deserialize(input);
            assertEquals(-1, input.read());
        }
        assertEquals(audience, restored);
        assertArrayEquals(expected, restored.toArray());
        assertEquals(4, restored.getLongCardinality());

        System.out.printf("Returning rows=%d, unique=%d. Consent rows=%d, unique=%d.%n",
                returningRows.length, returning.getLongCardinality(), consentRows.length, consent.getLongCardinality());
        System.out.printf("Intersection=%d, exclusions=%s, final audience=%s, portable bytes=%d%n",
                consentedReturning.getLongCardinality(), Arrays.toString(blocked.toArray()),
                Arrays.toString(restored.toArray()), portableBytes.length);
    }
}
