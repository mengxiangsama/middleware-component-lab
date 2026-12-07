import java.nio.CharBuffer;
import java.nio.charset.StandardCharsets;
import java.text.BreakIterator;
import java.util.Locale;

class CompareJdk21 {
    static String fit(String s, int max) throws Exception {
        if (max < 0) throw new IllegalArgumentException("negative budget");
        var utf8 = StandardCharsets.UTF_8;
        if (utf8.newEncoder().encode(CharBuffer.wrap(s)).remaining() <= max) return s;
        var boundaries = BreakIterator.getCharacterInstance(Locale.ROOT);
        boundaries.setText(s);
        int start = boundaries.first(), remaining = max;
        for (int end = boundaries.next(); end != BreakIterator.DONE; end = boundaries.next()) {
            int bytes = s.substring(start, end).getBytes(utf8).length;
            if (bytes > remaining) break;
            start = end;
            remaining -= bytes;
        }
        return s.substring(0, start);
    }

    static void eq(String expected, String got) {
        if (!expected.equals(got)) throw new AssertionError("expected " + expected + ", got " + got);
    }

    public static void main(String[] args) throws Exception {
        System.out.println("JDK character boundaries on " + Runtime.version());
        eq("仓库", fit("仓库👩🏽‍💻A", 10));
        eq("仓库👩🏽‍💻", fit("仓库👩🏽‍💻A", 21));
        eq("e\u0301", fit("e\u0301X", 3));
        String indic = "\u0915\u094D\u0924";
        String six = fit(indic, 6);
        if (!six.equals("") && !six.equals("\u0915\u094D")) {
            throw new AssertionError("unexpected boundary for the same three code points: " + six);
        }
        eq(indic, fit(indic, 9));
        System.out.printf("Chinese/emoji and accent agree, Indic 6-byte prefix: %d bytes, code points %s%n",
                six.getBytes(StandardCharsets.UTF_8).length,
                six.codePoints().mapToObj(cp -> String.format("U+%04X", cp)).toList());
    }
}
