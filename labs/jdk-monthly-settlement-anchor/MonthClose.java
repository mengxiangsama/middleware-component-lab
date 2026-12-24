import java.time.Instant;
import java.time.YearMonth;
import java.time.ZoneId;
import java.util.List;

public class MonthClose {
    record Window(Instant start, Instant end) {
        static Window of(YearMonth period, ZoneId zone) {
            return new Window(period.atDay(1).atStartOfDay(zone).toInstant(),
                period.plusMonths(1).atDay(1).atStartOfDay(zone).toInstant());
        }

        // certifiedBefore is an exclusive coverage boundary, not the latest event timestamp.
        boolean ready(Instant now, Instant certifiedBefore) {
            return !now.isBefore(end) && certifiedBefore != null && !certifiedBefore.isBefore(end);
        }

        boolean contains(Instant instant) {
            return !instant.isBefore(start) && instant.isBefore(end);
        }
    }

    record Posting(String id, Instant occurred, long cents) {}

    static Posting post(String id, String occurred, long cents) {
        return new Posting(id, Instant.parse(occurred), cents);
    }

    static void expect(boolean ok, String message) {
        if (!ok) throw new AssertionError(message);
    }

    public static void main(String[] args) {
        var beijing = ZoneId.of("Asia/Shanghai");
        // Pass the saved business month, not YearMonth.now() during a later replay.
        var march = Window.of(YearMonth.of(2026, 3), beijing);
        var april = Window.of(YearMonth.of(2026, 4), beijing);
        var start = Instant.parse("2026-02-28T16:00:00Z");
        var end = Instant.parse("2026-03-31T16:00:00Z");
        expect(march.start.equals(start) && march.end.equals(end), "Beijing March window");
        expect(april.start.equals(march.end), "adjacent windows have no gap");
        expect(!march.ready(end.minusMillis(1), end), "clock before cutoff");
        expect(!march.ready(end, null), "unknown input coverage");
        expect(!march.ready(end.plusSeconds(60), end.minusMillis(1)), "input lag after cutoff");
        expect(march.ready(end, end), "covered exactly to cutoff");
        var postings = List.of(
            post("PREVIOUS", "2026-02-28T15:59:59.999Z", 1000),
            post("START", "2026-02-28T16:00:00Z", 120),
            post("LAST", "2026-03-31T15:59:59.999Z", 180),
            post("NEXT", "2026-03-31T16:00:00Z", 500));
        var marchRows = postings.stream().filter(p -> march.contains(p.occurred())).toList();
        var aprilRows = postings.stream().filter(p -> april.contains(p.occurred())).toList();
        expect(marchRows.stream().map(Posting::id).toList().equals(List.of("START", "LAST")),
            "March posting identities");
        expect(marchRows.stream().mapToLong(Posting::cents).sum() == 300, "March cents");
        expect(aprilRows.stream().map(Posting::id).toList().equals(List.of("NEXT")),
            "April posting identity");
        System.out.println("Beijing March: " + march.start + " <= posting < " + march.end);
        System.out.println("Early / unknown / lagged: hold; equal clock and certified cutoff: ready");
        System.out.println("March START+LAST = 300 cents; NEXT appears only in April");
    }
}
