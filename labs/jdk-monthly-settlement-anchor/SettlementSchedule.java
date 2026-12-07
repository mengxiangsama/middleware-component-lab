import java.time.LocalDate;
import java.time.YearMonth;
import java.util.ArrayList;
import java.util.List;

class SettlementSchedule {
    // A configured nominal day, not the clamped day from the last execution.
    static LocalDate due(YearMonth month, int nominalDay) {
        if (nominalDay < 1 || nominalDay > 31) {
            throw new IllegalArgumentException("nominal day must be 1..31");
        }
        return month.atDay(Math.min(nominalDay, month.lengthOfMonth()));
    }

    static List<String> plan(YearMonth start, int periods, int nominalDay) {
        var rows = new ArrayList<String>();
        for (int i = 0; i < periods; i++) {
            var period = start.plusMonths(i);
            rows.add(period + "=" + due(period, nominalDay));
        }
        return rows;
    }

    static void expect(Object actual, Object expected) {
        if (!actual.equals(expected)) throw new AssertionError(actual + " != " + expected);
    }

    public static void main(String[] args) {
        var jan = LocalDate.of(2026, 1, 31);
        var feb = jan.plusMonths(1);
        var naive = feb.plusMonths(1);
        expect(feb, LocalDate.of(2026, 2, 28));
        expect(naive, LocalDate.of(2026, 3, 28));
        var fixed = plan(YearMonth.from(jan), 4, 31);
        expect(fixed, List.of("2026-01=2026-01-31", "2026-02=2026-02-28",
                              "2026-03=2026-03-31", "2026-04=2026-04-30"));
        expect(due(YearMonth.of(2028, 2), 31), LocalDate.of(2028, 2, 29));
        expect(due(YearMonth.of(2026, 4), 29), LocalDate.of(2026, 4, 29));
        expect(plan(YearMonth.of(2026, 12), 2, 30),
               List.of("2026-12=2026-12-30", "2027-01=2027-01-30"));
        try {
            due(YearMonth.of(2026, 3), 32);
            throw new AssertionError("invalid rule accepted");
        } catch (IllegalArgumentException expected) {
            System.out.println("invalid_day=REJECTED");
        }
        System.out.println("naive_feb=" + feb + " naive_march=" + naive);
        System.out.println("anchored=" + String.join(",", fixed));
        System.out.println("leap_feb=2028-02-29 fixed_day_april=2026-04-29 year_rollover=PASS");
    }
}
