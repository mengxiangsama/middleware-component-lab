import java.math.BigDecimal;
import java.text.DecimalFormat;
import java.text.NumberFormat;
import java.text.ParsePosition;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.regex.Pattern;

class Verify {
    record Row(String waybill, String currency, String amount) {}

    // One supplier's explicit format: EUR, no sign, optional valid group separators, two decimals.
    private static final Pattern FORM = Pattern.compile(
        "(?:0|[1-9][0-9]{0,8}|[1-9][0-9]{0,2}(?:\\.[0-9]{3}){1,2}),[0-9]{2}");

    static DecimalFormat parser() {
        // DecimalFormat is mutable and not shared between concurrent imports.
        var format = (DecimalFormat) NumberFormat.getNumberInstance(Locale.GERMANY);
        format.setParseBigDecimal(true);
        return format;
    }

    static long cents(Row row, DecimalFormat format) {
        if (!"EUR".equals(row.currency()) || row.amount() == null || !FORM.matcher(row.amount()).matches())
            throw new IllegalArgumentException("invalid currency or number format: " + row.waybill());
        var end = new ParsePosition(0);
        var value = format.parse(row.amount(), end);
        if (!(value instanceof BigDecimal decimal) || end.getIndex() != row.amount().length())
            throw new IllegalArgumentException("incomplete decimal: " + row.waybill());
        return decimal.movePointRight(2).longValueExact();
    }

    static Map<String, Long> readBatch(List<Row> rows) {
        if (rows.isEmpty()) throw new IllegalArgumentException("empty batch");
        var result = new LinkedHashMap<String, Long>();
        var format = parser();
        for (Row row : rows) {
            if (row.waybill() == null || !row.waybill().matches("[0-9]{1,32}")
                || result.putIfAbsent(row.waybill(), cents(row, format)) != null)
                throw new IllegalArgumentException("invalid or repeated waybill");
        }
        return Map.copyOf(result);
    }

    static void same(Object actual, Object expected) {
        if (!expected.equals(actual)) throw new AssertionError("expected " + expected + ", got " + actual);
    }

    public static void main(String[] args) throws Exception {
        var loose = parser();
        same(loose.parse("17,49 USD"), new BigDecimal("17.49"));
        same(loose.parse("17.49"), new BigDecimal("1749"));
        var badGrouping = "12.34,56";
        var end = new ParsePosition(0);
        same(loose.parse(badGrouping, end), new BigDecimal("1234.56"));
        same(end.getIndex(), badGrouping.length());

        var baseline = Map.of("000041", 1200L);
        Map<String, Long> current = baseline;
        var valid = new Row("000042", "EUR", "1.234,50");
        var free = new Row("000043", "EUR", "0,00");
        for (var bad : List.of(new Row("000044", "EUR", "17.49"),
                               new Row("000044", "EUR", "17,49 USD"),
                               new Row("000044", "EUR", badGrouping),
                               new Row("000044", "USD", "17,49"),
                               new Row("000044", "EUR", ""),
                               new Row("000044", "EUR", null),
                               new Row("000044", "EUR", "17,491"),
                               new Row("000044", "EUR", "-1,00"),
                               new Row("000044", "EUR", "NaN"),
                               new Row("000042", "EUR", "17,49"))) {
            try {
                current = readBatch(List.of(valid, bad));
                throw new AssertionError("expected rejected input " + bad);
            } catch (IllegalArgumentException expected) {
                same(current, baseline);
            }
        }
        current = readBatch(List.of(valid, free, new Row("000044", "EUR", "17,49")));
        same(current, Map.of("000042", 123450L, "000043", 0L, "000044", 1749L));
        same(current.values().stream().mapToLong(Long::longValue).sum(), 125199L);
        System.out.println("PASS: loose grouping, dot and suffix controls; 10 bad batches keep old snapshot; new 3 waybills EUR 125199 cents");
    }
}
