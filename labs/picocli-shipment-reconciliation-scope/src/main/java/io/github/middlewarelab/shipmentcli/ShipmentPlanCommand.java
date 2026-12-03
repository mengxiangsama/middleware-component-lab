package io.github.middlewarelab.shipmentcli;

import picocli.CommandLine;
import picocli.CommandLine.ArgGroup;
import picocli.CommandLine.Command;
import picocli.CommandLine.Model.CommandSpec;
import picocli.CommandLine.Option;
import picocli.CommandLine.Spec;

import java.time.LocalDate;
import java.util.List;
import java.util.concurrent.Callable;
import java.util.stream.Collectors;

@Command(name = "plan-shipment-reconciliation", mixinStandardHelpOptions = true,
        description = "Print a shipment reconciliation plan for the chosen date and warehouse scope.")
public final class ShipmentPlanCommand implements Callable<Integer> {
    @Option(names = "--date", required = true, paramLabel = "YYYY-MM-DD", description = "Shipment date.")
    private LocalDate date;

    @ArgGroup(exclusive = true, multiplicity = "1")
    private WarehouseScope scope;

    @Spec
    private CommandSpec command;

    @Override
    public Integer call() {
        List<Warehouse> warehouses = scope.allWarehouses != null
                ? List.of(Warehouse.values())
                : List.of(scope.warehouse);
        String names = warehouses.stream().map(Enum::name).collect(Collectors.joining(","));
        command.commandLine().getOut().printf("date=%s warehouses=%s%n", date, names);
        return CommandLine.ExitCode.OK;
    }

    public static void main(String[] args) {
        System.exit(new CommandLine(new ShipmentPlanCommand()).execute(args));
    }

    private static final class WarehouseScope {
        @Option(names = "--warehouse", required = true, paramLabel = "EAST|WEST",
                description = "Plan reconciliation for one warehouse.")
        private Warehouse warehouse;

        @Option(names = "--all-warehouses", required = true, arity = "0", fallbackValue = "ALL",
                description = "Plan reconciliation for all listed warehouses.")
        private AllWarehouses allWarehouses;
    }

    private enum Warehouse {
        EAST, WEST
    }

    private enum AllWarehouses {
        ALL
    }
}
