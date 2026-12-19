import java.time.DateTimeException;
import java.time.Instant;
import java.time.LocalDateTime;
import java.time.ZoneId;
import java.time.ZoneOffset;
import java.time.ZonedDateTime;
import java.time.format.DateTimeFormatter;
import java.time.temporal.TemporalAccessor;
import java.time.zone.ZoneRulesProvider;
import java.util.Map;
import java.util.HashMap;

class Verify {
    private static final ZoneId DOCK = ZoneId.of("America/Los_Angeles");

    static Instant parseForDock(String input, ZoneId dockZone) {
        TemporalAccessor fields = DateTimeFormatter.ISO_ZONED_DATE_TIME.parse(input);
        if (!dockZone.equals(ZoneId.from(fields))) {
            throw new DateTimeException("request region does not match the dock");
        }
        return ZonedDateTime.ofStrict(
                LocalDateTime.from(fields), ZoneOffset.from(fields), dockZone).toInstant();
    }

    record Slot(Instant start, Instant end) {}

    static void reschedule(Map<String, Slot> bookings, String id, String start, String end) {
        Instant from = parseForDock(start, DOCK);
        Instant to = parseForDock(end, DOCK);
        if (!to.isAfter(from)) {
            throw new DateTimeException("end must be after start");
        }
        // Test double for the write boundary, not a capacity checker or DB.
        bookings.put(id, new Slot(from, to));
    }

    static void equal(Object actual, Object expected) {
        if (!expected.equals(actual)) {
            throw new AssertionError("expected " + expected + "; got " + actual);
        }
    }

    static void reject(Runnable action) {
        try {
            action.run();
        } catch (DateTimeException expected) {
            return;
        }
        throw new AssertionError("booking should have been rejected");
    }

    public static void main(String[] args) {
        String badWinter = "2026-01-15T10:00:00-07:00[America/Los_Angeles]";
        String gap = "2026-03-08T02:30:00-08:00[America/Los_Angeles]";
        var normalizedWinter = ZonedDateTime.parse(badWinter);
        var normalizedGap = ZonedDateTime.parse(gap);
        equal(normalizedWinter.toLocalDateTime(), LocalDateTime.parse("2026-01-15T09:00"));
        equal(normalizedGap.toLocalDateTime(), LocalDateTime.parse("2026-03-08T03:30"));
        System.out.println("plain parse altered the wall clock: " + normalizedWinter + "; " + normalizedGap);

        String early = "2026-11-01T01:30:00-07:00[America/Los_Angeles]";
        String late = "2026-11-01T01:30:00-08:00[America/Los_Angeles]";
        var book = new HashMap<String, Slot>();
        var original = new Slot(Instant.parse("2026-01-15T18:00:00Z"),
                                Instant.parse("2026-01-15T18:30:00Z"));
        book.put("B1", original);
        for (String bad : new String[] {badWinter, gap,
                "2026-01-15T10:00:00-08:00[America/Vancouver]",
                "2026-01-15T10:00:00-08:00",
                "2026-11-01T01:30:00[America/Los_Angeles]",
                "2026-02-30T10:00:00-08:00[America/Los_Angeles]",
                "2026-11-01T01:30:00-06:00[America/Los_Angeles]"}) {
            reject(() -> reschedule(book, "B1", bad, late));
            equal(book.get("B1"), original);
        }
        reject(() -> reschedule(book, "B1", early, badWinter)); // end invalid
        reject(() -> reschedule(book, "B1", late, early));      // UTC reverse
        reject(() -> reschedule(book, "B1", early, early));     // zero duration
        equal(book.get("B1"), original);
        reschedule(book, "B1", early, late);
        var corrected = new Slot(Instant.parse("2026-11-01T08:30:00Z"),
                                 Instant.parse("2026-11-01T09:30:00Z"));
        equal(book.get("B1"), corrected);
        equal(book.size(), 1);
        System.out.printf("tzdb=%s default=%s; bad slots kept original; overlap updated to %s%n",
                ZoneRulesProvider.getVersions(DOCK.getId()).lastKey(), ZoneId.systemDefault(), corrected);
    }
}
