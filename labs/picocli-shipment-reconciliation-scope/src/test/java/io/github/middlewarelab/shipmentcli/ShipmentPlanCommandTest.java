package io.github.middlewarelab.shipmentcli;

import org.junit.jupiter.api.Test;
import picocli.CommandLine;

import java.io.PrintWriter;
import java.io.StringWriter;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertTrue;

class ShipmentPlanCommandTest {
    @Test
    void createsOnlyTheRequestedPlan() {
        var one = execute("--date", "2026-11-30", "--warehouse", "EAST");
        assertEquals(0, one.exitCode(), one.stderr());
        assertEquals("date=2026-11-30 warehouses=EAST", one.stdout().strip());

        var all = execute("--date", "2026-11-30", "--all-warehouses");
        assertEquals(0, all.exitCode(), all.stderr());
        assertEquals("date=2026-11-30 warehouses=EAST,WEST", all.stdout().strip());

        System.out.println(one.stdout().strip());
        System.out.println(all.stdout().strip());
    }

    @Test
    void requiresAnExplicitWarehouseScope() {
        assertRejected(execute("--date", "2026-11-30"), "Missing required argument");
    }

    @Test
    void rejectsSelectingOneWarehouseAndAllWarehousesTogether() {
        assertRejected(execute("--date", "2026-11-30", "--warehouse", "EAST", "--all-warehouses"),
                "mutually exclusive");
    }

    @Test
    void rejectsAnInvalidCalendarDate() {
        assertRejected(execute("--date", "2026-02-30", "--warehouse", "EAST"), "--date");
    }

    @Test
    void displaysUsageWithHelpBeforeRequiringAPlan() {
        var help = execute("--help");
        assertEquals(0, help.exitCode(), help.stderr());
        assertTrue(help.stdout().contains("--warehouse"), help.stdout());
        assertTrue(help.stdout().contains("--all-warehouses"), help.stdout());
    }

    private static void assertRejected(Result result, String expectedError) {
        assertEquals(2, result.exitCode(), result.stderr());
        assertTrue(result.stdout().isEmpty(), result.stdout());
        assertTrue(result.stderr().contains(expectedError), result.stderr());
    }

    private static Result execute(String... arguments) {
        var stdout = new StringWriter();
        var stderr = new StringWriter();
        int exitCode = new CommandLine(new ShipmentPlanCommand())
                .setOut(new PrintWriter(stdout))
                .setErr(new PrintWriter(stderr))
                .execute(arguments);
        return new Result(exitCode, stdout.toString(), stderr.toString());
    }

    private record Result(int exitCode, String stdout, String stderr) {
    }
}
