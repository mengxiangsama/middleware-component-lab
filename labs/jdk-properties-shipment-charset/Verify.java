import java.io.ByteArrayInputStream;
import java.io.InputStreamReader;
import java.io.PushbackReader;
import java.nio.charset.CharacterCodingException;
import java.nio.charset.CodingErrorAction;
import java.nio.charset.StandardCharsets;
import java.util.Properties;

class Verify {
    static Properties readUtf8(byte[] bytes, boolean stripBom) throws Exception {
        var decoder = StandardCharsets.UTF_8.newDecoder()
            .onMalformedInput(CodingErrorAction.REPORT)
            .onUnmappableCharacter(CodingErrorAction.REPORT);
        try (var in = new PushbackReader(new InputStreamReader(new ByteArrayInputStream(bytes), decoder), 1)) {
            int first = in.read();
            if (first != -1 && (first != 0xfeff || !stripBom)) in.unread(first);
            var out = new Properties();
            out.load(in);
            return out;
        }
    }

    static Properties readLegacy(byte[] bytes) throws Exception {
        var out = new Properties();
        try (var in = new ByteArrayInputStream(bytes)) {
            out.load(in);
        }
        return out;
    }

    static void require(boolean ok, String why) {
        if (!ok) throw new AssertionError(why);
    }

    static String label(Properties config) {
        String name = config.getProperty("label.title");
        String tracking = config.getProperty("tracking");
        if (name == null || name.isBlank() || tracking == null || !tracking.matches("[0-9]{6}")) {
            throw new IllegalArgumentException("label contract not met");
        }
        return name + "/" + tracking;
    }

    public static void main(String[] args) throws Exception {
        String exp = "北仓-当日达/000021";
        String plain = "label.title=北仓-当日达\ntracking=000021\n";
        byte[] utf8 = plain.getBytes(StandardCharsets.UTF_8);
        String legacy = label(readLegacy(utf8));
        require(!exp.equals(legacy) && legacy.endsWith("/000021"), "legacy stream did not corrupt text");
        System.out.println("load(InputStream) accepts the file but label title is wrong: " + !legacy.equals(exp));

        String recovered = label(readUtf8(utf8, true));
        require(exp.equals(recovered), recovered);
        System.out.println("strict UTF-8 reader: " + recovered);

        byte[] marked = ("\ufeff" + plain).getBytes(StandardCharsets.UTF_8);
        var unstripped = readUtf8(marked, false);
        require(unstripped.getProperty("label.title") == null && unstripped.containsKey("\ufefflabel.title"),
                "BOM did not change the key");
        require(exp.equals(label(readUtf8(marked, true))), "BOM-aware loading failed");
        System.out.println("leading BOM moves the first key unless removed; BOM-aware reader matches plain UTF-8");

        String escaped = "label.title=" + String.join("", "\\u5317", "\\u4ed3", "-",
                                                       "\\u5f53", "\\u65e5", "\\u8fbe") + "\ntracking=000021\n";
        require(exp.equals(label(readLegacy(escaped.getBytes(StandardCharsets.US_ASCII)))),
                "legacy escape comparison failed");
        System.out.println("explicit legacy ASCII Unicode escape format remains readable");

        try {
            readUtf8(new byte[] { 'x', '=', (byte) 0xc3, 0x28 }, true);
            throw new AssertionError("malformed UTF-8 accepted");
        } catch (CharacterCodingException expected) {
            System.out.println("malformed UTF-8 rejected; candidate is not used");
        }
    }
}
