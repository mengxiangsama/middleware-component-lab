import java.io.IOException;
import java.nio.file.FileAlreadyExistsException;
import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.file.StandardOpenOption;
import java.time.Instant;
import java.time.LocalDate;
import java.time.ZoneId;
import java.time.format.DateTimeFormatter;
import java.util.Locale;

class VerifyArchive {
    static final ZoneId REPORT_ZONE = ZoneId.of("Asia/Shanghai");
    static final DateTimeFormatter DAILY = DateTimeFormatter.ISO_LOCAL_DATE;
    record Report(LocalDate day, long cents) {}

    static Path dailyFile(Path directory, LocalDate reportDay) {
        return directory.resolve("sales-" + DAILY.format(reportDay) + ".csv");
    }

    static String body(Report report) {
        return "report_date,paid_cents\n" + report.day() + "," + report.cents() + "\n";
    }

    static Report readExpected(Path file, LocalDate expected) throws IOException {
        var lines = Files.readAllLines(file);
        if (lines.size() != 2 || !lines.get(0).equals("report_date,paid_cents"))
            throw new IOException("bad report");
        var row = lines.get(1).split(",", -1);
        if (row.length != 2 || !row[0].equals(DAILY.format(expected)))
            throw new IOException("report date does not match requested date");
        return new Report(expected, Long.parseLong(row[1]));
    }

    static void equal(Object expr, Object expected) {
        if (!expected.equals(expr)) throw new AssertionError(expr + " != " + expected);
    }

    static void verify(Path root) throws IOException {
        var oldDay = Instant.parse("2025-12-31T16:00:00Z").atZone(REPORT_ZONE).toLocalDate();
        var newDay = Instant.parse("2026-12-31T16:00:00Z").atZone(REPORT_ZONE).toLocalDate();
        equal(oldDay, LocalDate.of(2026, 1, 1));
        equal(newDay, LocalDate.of(2027, 1, 1));
        var oldReport = new Report(oldDay, 1200);
        var newReport = new Report(newDay, 2400);
        var wrong = DateTimeFormatter.ofPattern("YYYY-MM-dd", Locale.UK);
        var legacyDir = Files.createDirectory(root.resolve("legacy"));
        var legacyOld = legacyDir.resolve(oldDay.format(wrong) + ".csv");
        var legacyNew = legacyDir.resolve(newDay.format(wrong) + ".csv");
        equal(legacyOld, legacyNew);
        Files.writeString(legacyOld, body(oldReport));
        Files.writeString(legacyNew, body(newReport));
        equal(readExpected(legacyNew, newDay), newReport);
        try {
            readExpected(legacyOld, oldDay);
            throw new AssertionError("old period accepted new body's date");
        } catch (IOException ex) {
            equal(ex.getMessage(), "report date does not match requested date");
        }

        var fixedDir = Files.createDirectory(root.resolve("fixed"));
        var first = dailyFile(fixedDir, oldDay);
        var second = dailyFile(fixedDir, newDay);
        Files.writeString(first, body(oldReport), StandardOpenOption.CREATE_NEW);
        Files.writeString(second, body(newReport), StandardOpenOption.CREATE_NEW);
        equal(readExpected(first, oldDay), oldReport);
        equal(readExpected(second, newDay), newReport);
        try {
            Files.writeString(first, body(new Report(oldDay, 9999)), StandardOpenOption.CREATE_NEW);
            throw new AssertionError("archived daily file overwritten");
        } catch (FileAlreadyExistsException expected) {
            equal(readExpected(first, oldDay), oldReport);
        }
        System.out.println("legacy collision " + legacyOld.getFileName() + " detected; "
                         + first.getFileName() + " = 1200, " + second.getFileName() + " = 2400");
    }

    public static void main(String[] args) throws IOException {
        var root = Files.createTempDirectory("sales-archive-");
        try {
            verify(root);
        } finally {
            try (var paths = Files.walk(root)) {
                for (var p : paths.sorted(java.util.Comparator.reverseOrder()).toList())
                    Files.deleteIfExists(p);
            }
        }
    }
}
