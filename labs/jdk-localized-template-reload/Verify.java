import java.io.IOException;
import java.io.StringReader;
import java.math.BigDecimal;
import java.text.AttributedCharacterIterator;
import java.text.DecimalFormat;
import java.text.DecimalFormatSymbols;
import java.text.MessageFormat;
import java.util.ArrayList;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.Properties;
import java.util.concurrent.atomic.AtomicReference;

public final class Verify {
    private static final Locale ID = Locale.forLanguageTag("id-ID");
    private static final String MONEY_PATTERN = "#,##0.00";
    private static final String N = ",number," + MONEY_PATTERN;
    private static final String GOOD = "Dari {0} hingga {1}; minimum {2" + N + "}; sisa {3" + N + "}";
    private static final String REORDERED = "Sisa {3" + N + "}; minimum {2" + N + "}; {1} akhir, {0} awal";
    private static final Notice PROBE = new Notice("14/12 09:00", "14/12 18:00",
            new BigDecimal("1234.50"), new BigDecimal("12.34"));
    private static final List<String> EXPECTED = List.of("14/12 09:00", "14/12 18:00", "1.234,50", "12,34");

    record Notice(String start, String end, BigDecimal minimum, BigDecimal remaining) {
        Object[] arguments() {
            return new Object[]{start, end, minimum, remaining};
        }
    }

    static final class Templates {
        private final AtomicReference<Map<String, String>> active = new AtomicReference<>();

        // Fixed locale/keys in this lab. One ordered update stream per locale in service.
        void apply(String body) throws IOException {
            if (body.length() > 16_384) throw new IllegalArgumentException("bundle too large");
            var parsed = new Properties() {
                @Override public synchronized Object put(Object key, Object value) {
                    if (containsKey(key)) throw new IllegalArgumentException("duplicate template key");
                    return super.put(key, value);
                }
            };
            parsed.load(new StringReader(body));
            if (parsed.size() != 2) throw new IllegalArgumentException("expected exactly banner and detail");
            var candidate = Map.of("banner", required(parsed, "banner"), "detail", required(parsed, "detail"));
            candidate.values().forEach(Verify::validate);
            active.set(candidate);
        }

        // Extra trailing zeros are harmless. A nonzero sub-cent digit would change the amount.
        private static boolean fitsDisplay(BigDecimal amount) {
            return amount != null && (amount.scale() <= 2 || amount.stripTrailingZeros().scale() <= 2);
        }

        // Standalone spaces and directional marks are not a time. Preserve them inside labels.
        private static boolean hasTimeText(String text) {
            return text != null && text.codePoints().anyMatch(c ->
                    !Character.isWhitespace(c) && !Character.isSpaceChar(c)
                            && Character.getType(c) != Character.FORMAT);
        }

        Map<String, String> render(Notice notice) {
            var version = active.get();
            if (version == null) throw new IllegalStateException("no validated templates");
            if (notice == null || !hasTimeText(notice.start()) || !hasTimeText(notice.end())
                    || !fitsDisplay(notice.minimum()) || !fitsDisplay(notice.remaining())) {
                return Map.of(); // Withhold both notices for this request only.
            }
            return Map.of("banner", renderOne(version.get("banner"), notice), "detail", renderOne(version.get("detail"), notice));
        }

        private static String required(Properties p, String key) {
            var value = p.getProperty(key);
            if (value == null || value.isBlank()) throw new IllegalArgumentException("missing " + key);
            return value;
        }
    }

    private static String renderOne(String pattern, Notice notice) {
        return new MessageFormat(pattern, ID).format(notice.arguments());
    }

    private static void validate(String pattern) {
        var formatter = new MessageFormat(pattern, ID);
        var orderedMoney = new DecimalFormat(MONEY_PATTERN, DecimalFormatSymbols.getInstance(ID));
        for (var format : formatter.getFormats()) {
            if (format != null && !orderedMoney.equals(format)) {
                throw new IllegalArgumentException("unsupported number format");
            }
        }
        var formats = formatter.getFormatsByArgumentIndex();
        if (formats.length != 4 || formats[0] != null || formats[1] != null
                || !(formats[2] instanceof DecimalFormat) || !(formats[3] instanceof DecimalFormat)) {
            throw new IllegalArgumentException("wrong start/end or amount formats");
        }
        List<Integer> seen = new ArrayList<>();
        var field = MessageFormat.Field.ARGUMENT;
        AttributedCharacterIterator it = formatter.formatToCharacterIterator(PROBE.arguments());
        for (int i = it.getBeginIndex(); i < it.getEndIndex();) {
            it.setIndex(i);
            int end = it.getRunLimit(field);
            var arg = it.getAttribute(field);
            var value = new StringBuilder();
            for (int j = i; j < end; j++) value.append(it.setIndex(j));
            if (arg instanceof Integer index) {
                if (index < 0 || index >= EXPECTED.size() || seen.contains(index)
                        || !EXPECTED.get(index).contentEquals(value)) {
                    throw new IllegalArgumentException("wrong or repeated arguments");
                }
                seen.add(index);
            } else if (value.indexOf("{") >= 0 || value.indexOf("}") >= 0) {
                throw new IllegalArgumentException("visible braces not allowed in these notices");
            }
            i = end;
        }
        if (seen.size() != 4) throw new IllegalArgumentException("missing arguments");
    }

    static Templates sampleTemplates() throws IOException {
        var templates = new Templates();
        templates.apply(bundle(GOOD, REORDERED));
        return templates;
    }

    private static String bundle(String banner, String detail) {
        return "banner=" + banner + "\ndetail=" + detail + "\n";
    }

    private static void check(boolean ok, String description) {
        if (!ok) throw new AssertionError(description);
    }

    private static void reject(Templates templates, String content, Map<String, String> before) throws IOException {
        var parsed = new Properties();
        parsed.load(new StringReader(content)); // All examples below are valid properties.
        try {
            templates.apply(content);
            throw new AssertionError("bad bundle replaced active copy: " + content);
        } catch (IllegalArgumentException expected) {
            check(templates.render(PROBE).equals(before), "last good bundle not preserved");
        }
    }

    private static void checkRequestWindow(Templates templates, Map<String, String> before) {
        var absent = new Notice(PROBE.start(), null, PROBE.minimum(), PROBE.remaining());
        check(renderOne(GOOD, absent).contains("hingga null"), "null end control");
        check(!"\u00a0".isBlank(), "no-break space control");
        int rejected = 0;
        for (String missing : new String[]{null, "", " \t", "\u00a0", "\u202f", "\u200b", " \u200e\u00a0"}) {
            var noStart = new Notice(missing, PROBE.end(), PROBE.minimum(), PROBE.remaining());
            var noEnd = new Notice(PROBE.start(), missing, PROBE.minimum(), PROBE.remaining());
            for (Notice request : List.of(noStart, noEnd)) {
                check(templates.render(request).isEmpty(), "incomplete time window exposed");
                check(templates.render(request).isEmpty(), "retry exposed incomplete window");
                check(templates.render(PROBE).equals(before), "valid request did not recover");
                rejected++;
            }
        }
        check(templates.render(null).isEmpty(), "absent notice");
        var localized = new Notice("09:00\u202fAM", "06:00\u202fPM", PROBE.minimum(), BigDecimal.ZERO);
        var pair = templates.render(localized);
        check(pair.size() == 2 && pair.values().stream().allMatch(text ->
                text.contains(localized.start()) && text.contains(localized.end()) && text.contains("0,00")),
                "valid localized time or actual zero lost");
        System.out.println("CHECK raw_end=null incomplete=" + rejected
                + " notices=0 retry=0 recovered=" + pair.size());
    }

    private static void checkRequestAmounts(Templates templates, Map<String, String> before) {
        for (String raw : List.of("0.004", "0.006")) {
            var order = new Notice("09:00", "18:00", PROBE.minimum(), new BigDecimal(raw));
            var rounded = renderOne(GOOD, order);
            check(rounded.endsWith(raw.equals("0.004") ? "sisa 0,00" : "sisa 0,01"), "rounding control");
            check(templates.render(order).isEmpty(), "rounded remainder exposed");
            check(templates.render(order).isEmpty(), "replay exposed a stale amount");
            System.out.println("raw " + raw + " -> " + rounded + " | guarded notices=0");
        }
        check(templates.render(new Notice("09:00", "18:00", new BigDecimal("100.001"),
                BigDecimal.ONE)).isEmpty(), "rounded minimum exposed");
        check(templates.render(new Notice("09:00", "18:00", null, BigDecimal.ONE)).isEmpty(),
                "missing minimum exposed");
        check(templates.render(new Notice("09:00", "18:00", PROBE.minimum(), null)).isEmpty(),
                "missing remainder exposed");
        var exact = new Notice("09:00", "18:00", new BigDecimal("12.340"), new BigDecimal("0.010"));
        var expected = "Dari 09:00 hingga 18:00; minimum 12,34; sisa 0,01";
        check(templates.render(exact).equals(Map.of("banner", expected, "detail", expected)), "exact cents");
        check(templates.render(PROBE).equals(before), "request changed the active language pack");
        System.out.println("PASS same templates, both notices: " + expected);
    }

    public static void main(String[] args) throws IOException {
        var previous = Locale.getDefault(Locale.Category.FORMAT);
        Locale.setDefault(Locale.Category.FORMAT, Locale.US);
        try {
            var templates = new Templates();
            templates.apply(bundle(GOOD, GOOD));
            var active = templates.render(PROBE);
            var goodMessage = "Dari 14/12 09:00 hingga 14/12 18:00; minimum 1.234,50; sisa 12,34";
            check(active.equals(Map.of("banner", goodMessage, "detail", goodMessage)), "id-ID output");
            var usingDefault = MessageFormat.format(GOOD, PROBE.arguments());
            check(usingDefault.contains("1,234.50") && usingDefault.contains("12.34"), "default locale control");

            checkRequestAmounts(templates, active);
            checkRequestWindow(templates, active);
            reject(templates, bundle(REORDERED, "Minimum {}"), active);
            String missing = "Dari {0} hingga {1}; minimum {2" + N + "}";
            check(new MessageFormat(missing, ID).format(PROBE.arguments()).endsWith("1.234,50"), "valid missing control");
            reject(templates, bundle(REORDERED, missing), active);
            reject(templates, bundle(REORDERED, GOOD.replace("{3" + N + "}", "'{3}'")), active);
            reject(templates, bundle(REORDERED, GOOD.replace("{3" + N + "}", "{2" + N + "}")), active);
            reject(templates, bundle(REORDERED, GOOD + " {4}"), active);
            reject(templates, "banner=" + GOOD + "\n", active);

            reject(templates, bundle(GOOD, GOOD) + "detail=" + REORDERED, active);
            reject(templates, bundle(GOOD, GOOD) + "revision=7", active);
            templates.apply(bundle(REORDERED, GOOD));
            var reordered = templates.render(PROBE);
            checkRequestWindow(templates, reordered);
            check(reordered.equals(Map.of("banner",
                    "Sisa 12,34; minimum 1.234,50; 14/12 18:00 akhir, 14/12 09:00 awal",
                    "detail", goodMessage)), "legitimate reorder");
            var other = new Notice("15/12 09:00", "15/12 18:00", new BigDecimal("2000"), BigDecimal.ZERO);
            check(templates.render(other).get("banner").startsWith("Sisa 0,00; minimum 2.000,00;"),
                    "different request values");
            System.out.println("default US: " + usingDefault);
            System.out.println("validated id-ID: " + goodMessage);
            System.out.println("eight invalid properties bundles rejected; both previous templates unchanged");
            System.out.println("reordered release: " + reordered.get("banner"));
        } finally {
            Locale.setDefault(Locale.Category.FORMAT, previous);
        }
    }
}
