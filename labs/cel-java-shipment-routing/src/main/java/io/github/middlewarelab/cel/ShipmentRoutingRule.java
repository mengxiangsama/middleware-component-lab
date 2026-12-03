package io.github.middlewarelab.cel;

import dev.cel.common.CelValidationException;
import dev.cel.common.types.SimpleType;
import dev.cel.compiler.CelCompiler;
import dev.cel.compiler.CelCompilerFactory;
import dev.cel.runtime.CelEvaluationException;
import dev.cel.runtime.CelRuntime;
import dev.cel.runtime.CelRuntimeFactory;

import java.util.Map;

public final class ShipmentRoutingRule {
    private static final CelCompiler COMPILER = CelCompilerFactory.standardCelCompilerBuilder()
            .addVar("warehouse", SimpleType.STRING)
            .addVar("cartons", SimpleType.INT)
            .addVar("weightGrams", SimpleType.INT)
            .addVar("merchantExpressEnabled", SimpleType.BOOL)
            .setResultType(SimpleType.BOOL)
            .build();
    private static final CelRuntime RUNTIME = CelRuntimeFactory.plannerRuntimeBuilder().build();

    private final CelRuntime.Program program;

    private ShipmentRoutingRule(CelRuntime.Program program) {
        this.program = program;
    }

    public static ShipmentRoutingRule compile(String expression)
            throws CelValidationException, CelEvaluationException {
        var checked = COMPILER.compile(expression).getAst();
        return new ShipmentRoutingRule(RUNTIME.createProgram(checked));
    }

    public Route route(Shipment shipment) throws CelEvaluationException {
        boolean express = (Boolean) program.eval(Map.of(
                "warehouse", shipment.warehouse(),
                "cartons", shipment.cartons(),
                "weightGrams", shipment.weightGrams(),
                "merchantExpressEnabled", shipment.merchantExpressEnabled()
        ));
        return express ? Route.SAME_DAY_EXPRESS : Route.STANDARD_DELIVERY;
    }

    public record Shipment(String warehouse, long cartons, long weightGrams, boolean merchantExpressEnabled) {
    }

    public enum Route {
        SAME_DAY_EXPRESS, STANDARD_DELIVERY
    }
}
