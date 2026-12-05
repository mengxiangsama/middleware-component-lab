import java.time.*;
import java.time.format.*;
import java.util.Locale;

class Verify {
    static final DateTimeFormatter BUSINESS = DateTimeFormatter.ofPattern("uuuu-MM-dd", Locale.ROOT)
        .withResolverStyle(ResolverStyle.STRICT);
    static LocalDate date(String input) {
        if(!input.matches("[0-9]{4}-[0-9]{2}-[0-9]{2}"))
            throw new DateTimeParseException("expected yyyy-MM-dd shape",input,0);
        LocalDate value=LocalDate.parse(input,BUSINESS);
        if(value.getYear()<2000 || value.getYear()>2100)
            throw new DateTimeParseException("out of accounting date range",input,0);
        return value;
    }
    static void eq(Object got,Object want) {
        if(!got.equals(want)) throw new AssertionError("wanted "+want+", got "+got);
    }
    static void reject(String text) {
        try {date(text);throw new AssertionError("accepted "+text);}
        catch(DateTimeParseException expected) {}
    }
    public static void main(String[] args) {
        var defaultSmart=DateTimeFormatter.ofPattern("uuuu-MM-dd",Locale.ROOT);
        eq(LocalDate.parse("2026-02-29",defaultSmart),LocalDate.of(2026,2,28));
        eq(LocalDate.parse("2026-02-29",defaultSmart.withResolverStyle(ResolverStyle.LENIENT)),LocalDate.of(2026,3,1));
        for(String input:new String[]{"2026-02-29","2026-04-31","2100-02-29","2026-2-09","0000-01-01"})
            reject(input);
        eq(date("2024-02-29"),LocalDate.of(2024,2,29));
        eq(date("2000-02-29"),LocalDate.of(2000,2,29));
        var shanghai=Instant.parse("2025-12-27T16:00:00Z").atZone(ZoneId.of("Asia/Shanghai")).toLocalDate();
        eq(shanghai.format(DateTimeFormatter.ofPattern("YYYY-MM-dd",Locale.US)),"2026-12-28");
        eq(shanghai.format(BUSINESS),"2025-12-28");
        System.out.println("2026-02-29: SMART -> 2026-02-28; LENIENT -> 2026-03-01; STRICT rejects");
        System.out.println("Shanghai 2025-12-28 filenames: YYYY gives 2026-12-28, uuuu preserves calendar date");
    }
}
