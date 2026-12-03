package io.github.middlewarelab.shipmentcalcite;

import org.apache.calcite.DataContext;
import org.apache.calcite.linq4j.Enumerable;
import org.apache.calcite.linq4j.Linq4j;
import org.apache.calcite.plan.RelOptUtil;
import org.apache.calcite.rel.type.RelDataType;
import org.apache.calcite.rel.type.RelDataTypeFactory;
import org.apache.calcite.rex.RexCall;
import org.apache.calcite.rex.RexInputRef;
import org.apache.calcite.rex.RexLiteral;
import org.apache.calcite.rex.RexNode;
import org.apache.calcite.schema.FilterableTable;
import org.apache.calcite.schema.impl.AbstractTable;
import org.apache.calcite.sql.SqlKind;
import org.apache.calcite.sql.type.SqlTypeName;
import org.apache.calcite.util.NlsString;

import java.util.List;
import java.util.Map;
import java.util.stream.Collectors;

public class ShipmentTable extends AbstractTable implements FilterableTable {
    private static final int WAREHOUSE_COLUMN = 1;

    public record Shipment(String id, String warehouse, int parcels) {
    }

    public record ScanTrace(List<SqlKind> incoming, String warehouse,
                            List<SqlKind> remaining, List<String> emittedIds) {
    }

    private final List<Shipment> all;
    private final Map<String, List<Shipment>> byWarehouse;
    private ScanTrace lastScan;

    public ShipmentTable(List<Shipment> shipments) {
        all = List.copyOf(shipments);
        byWarehouse = all.stream().collect(Collectors.groupingBy(Shipment::warehouse));
    }

    @Override
    public RelDataType getRowType(RelDataTypeFactory factory) {
        return factory.builder()
                .add("SHIPMENT_ID", SqlTypeName.VARCHAR)
                .add("WAREHOUSE", SqlTypeName.VARCHAR)
                .add("PARCELS", SqlTypeName.INTEGER)
                .build();
    }

    @Override
    public Enumerable<Object[]> scan(DataContext context, List<RexNode> filters) {
        var incoming = kinds(filters);
        var rows = all;
        String appliedWarehouse = null;
        for (var pending = filters.iterator(); pending.hasNext(); ) {
            var filter = pending.next();
            var warehouse = RelOptUtil.conjunctions(filter).stream()
                    .map(ShipmentTable::warehouseEquality)
                    .filter(value -> value != null && byWarehouse.containsKey(value))
                    .findFirst()
                    .orElse(null);
            if (warehouse != null) {
                rows = byWarehouse.get(warehouse);
                appliedWarehouse = warehouse;
                // A mixed AND still needs the original expression evaluated by Calcite.
                if (filter.getKind() == SqlKind.EQUALS) {
                    pending.remove();
                }
                break;
            }
        }

        lastScan = new ScanTrace(incoming, appliedWarehouse, kinds(filters),
                rows.stream().map(Shipment::id).toList());
        return Linq4j.asEnumerable(rows).select(row -> new Object[]{row.id(), row.warehouse(), row.parcels()});
    }

    public ScanTrace lastScan() {
        return lastScan;
    }

    private static String warehouseEquality(RexNode filter) {
        if (filter instanceof RexCall call && call.getKind() == SqlKind.EQUALS) {
            var left = call.getOperands().get(0);
            var right = call.getOperands().get(1);
            var value = literalForWarehouse(left, right);
            return value != null ? value : literalForWarehouse(right, left);
        }
        return null;
    }

    private static String literalForWarehouse(RexNode column, RexNode value) {
        if (column instanceof RexInputRef reference && reference.getIndex() == WAREHOUSE_COLUMN
                && value instanceof RexLiteral literal && literal.getValue() instanceof NlsString text) {
            return text.getValue();
        }
        return null;
    }

    private static List<SqlKind> kinds(List<RexNode> filters) {
        return filters.stream().map(RexNode::getKind).toList();
    }
}
