import java.nio.charset.StandardCharsets;
import java.security.GeneralSecurityException;
import java.security.MessageDigest;
import java.time.Clock;
import java.time.Duration;
import java.time.Instant;
import java.time.ZoneOffset;
import java.util.Arrays;
import java.util.HexFormat;
import javax.crypto.Mac;
import javax.crypto.spec.SecretKeySpec;

class ShipmentCallbackMac {
    static final HexFormat HEX = HexFormat.of();

    static Mac mac(byte[] key) throws GeneralSecurityException {
        var signer = Mac.getInstance("HmacSHA256");
        signer.init(new SecretKeySpec(key, "HmacSHA256"));
        return signer;
    }

    static byte[] tag(String timestamp, byte[] raw, byte[] key) throws GeneralSecurityException {
        var authenticator = mac(key);
        authenticator.update(timestamp.getBytes(StandardCharsets.US_ASCII));
        authenticator.update((byte) '.');
        return authenticator.doFinal(raw);
    }

    static boolean verifies(String timestamp, byte[] raw, String signature, byte[] key, Clock clock)
            throws GeneralSecurityException {
        if (!timestamp.matches("[0-9]{1,12}") || !signature.matches("[0-9a-fA-F]{64}")) return false;
        var signedAt = Instant.ofEpochSecond(Long.parseLong(timestamp));
        if (Duration.between(signedAt, clock.instant()).abs().compareTo(Duration.ofMinutes(5)) > 0) {
            return false;
        }
        return MessageDigest.isEqual(tag(timestamp, raw, key), HEX.parseHex(signature));
    }

    static void check(boolean expected, boolean actual, String label) {
        if (actual != expected) throw new AssertionError(label);
        System.out.println(label + ": " + (actual ? "accepted" : "rejected"));
    }

    public static void main(String[] args) throws GeneralSecurityException {
        var testKey = new byte[20];
        Arrays.fill(testKey, (byte) 0x0b);
        var vector = mac(testKey).doFinal("Hi There".getBytes(StandardCharsets.US_ASCII));
        if (!HEX.formatHex(vector).equals("b0344c61d8db38535ca8afceaf0bf12b" +
                "881dc200c9833da726e9376c2e32cff7")) {
            throw new AssertionError("RFC 4231 test case 1");
        }

        var now = Instant.parse("2026-12-04T04:00:00Z");
        var clock = Clock.fixed(now, ZoneOffset.UTC);
        var timestamp = Long.toString(now.getEpochSecond());
        var raw = "{\"warehouse\":\"东仓\", \"shipment\":\"S-101\"}\n".getBytes(StandardCharsets.UTF_8);
        var signature = HEX.formatHex(tag(timestamp, raw, testKey));
        var reencoded = "{\"warehouse\":\"东仓\",\"shipment\":\"S-101\"}\n".getBytes(StandardCharsets.UTF_8);

        check(true, verifies(timestamp, raw, signature, testKey, clock), "original body");
        check(false, verifies(timestamp, reencoded, signature, testKey, clock), "normalized body");
        var wrongKey = new byte[testKey.length];
        check(false, verifies(timestamp, raw, signature, wrongKey, clock), "wrong key");
        check(false, verifies(timestamp, raw, "not-hex", testKey, clock), "invalid signature format");
        for (int seconds : new int[]{300, 301, -300, -301}) {
            var shifted = Clock.fixed(now.plusSeconds(seconds), ZoneOffset.UTC);
            check(Math.abs(seconds) == 300, verifies(timestamp, raw, signature, testKey, shifted),
                    "clock offset " + seconds);
        }
        check(true, verifies(timestamp, raw, signature, testKey, clock), "same callback within window");
    }
}
