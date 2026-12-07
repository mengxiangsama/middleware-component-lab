import com.ibm.icu.text.BreakIterator;
import com.ibm.icu.util.ULocale;
import com.ibm.icu.util.VersionInfo;
import java.nio.CharBuffer;
import java.nio.charset.CharacterCodingException;
import java.nio.charset.StandardCharsets;

class LabelPrefix {
    static String fit(String text, int budget) throws CharacterCodingException {
        if (budget < 0) {
            throw new IllegalArgumentException("negative byte budget");
        }
        // Report malformed UTF-16 instead of silently replacing unpaired surrogates.
        var utf8 = StandardCharsets.UTF_8;
        if (utf8.newEncoder().encode(CharBuffer.wrap(text)).remaining() <= budget) {
            return text;
        }
        BreakIterator it = BreakIterator.getCharacterInstance(ULocale.ROOT);
        it.setText(text);
        int from = it.first(), used = 0;
        for (int end = it.next(); end != BreakIterator.DONE; end = it.next()) {
            int bytes = text.substring(from, end).getBytes(utf8).length;
            if (bytes > budget - used) {
                break;
            }
            used += bytes;
            from = end;
        }
        return text.substring(0, from);
    }

    private static String byCodePoint(String text, int budget) {
        int used = 0, end = 0;
        for (int cp : text.codePoints().toArray()) {
            int n = new String(Character.toChars(cp)).getBytes(StandardCharsets.UTF_8).length;
            if (n > budget - used) {
                break;
            }
            used += n;
            end += Character.charCount(cp);
        }
        return text.substring(0, end);
    }

    private static void check(String label, String expected, String value) {
        if (!value.equals(expected)) {
            throw new AssertionError(label + ": expected " + expected + " but received " + value);
        }
        System.out.printf("%s: %d UTF-8 bytes, %s%n", label,
                value.getBytes(StandardCharsets.UTF_8).length, value.isEmpty() ? "(empty)" : value);
    }

    public static void main(String[] args) throws Exception {
        System.out.println("ICU4J " + VersionInfo.ICU_VERSION);
        String title = "仓库👩🏽‍💻A";
        check("code-point 10-byte counter (wrong)", "仓库👩", byCodePoint(title, 10));
        check("cluster 10 bytes", "仓库", fit(title, 10));
        check("cluster one byte short of emoji", "仓库", fit(title, 20));
        check("cluster complete emoji at 21", "仓库👩🏽‍💻", fit(title, 21));
        check("whole title at 22", title, fit(title, 22));
        check("plain e would lose accent", "", fit("e\u0301X", 1));
        check("combining accent remains original", "e\u0301", fit("e\u0301X", 3));
        check("zero budget", "", fit(title, 0));
        try {
            fit("\uD800x", 5);
            throw new AssertionError("accepted an unpaired surrogate");
        } catch (CharacterCodingException expected) {
            System.out.println("unpaired surrogate rejected");
        }
        try {
            fit(title, -1);
            throw new AssertionError("accepted a negative budget");
        } catch (IllegalArgumentException expected) {
            System.out.println("negative budget rejected");
        }
        System.out.println("PASS");
    }
}
