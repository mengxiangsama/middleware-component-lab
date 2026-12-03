package io.github.middlewarelab.datapermission;

import com.baomidou.mybatisplus.extension.plugins.handler.MultiDataPermissionHandler;
import net.sf.jsqlparser.expression.Expression;
import net.sf.jsqlparser.expression.LongValue;
import net.sf.jsqlparser.expression.StringValue;
import net.sf.jsqlparser.expression.operators.relational.EqualsTo;
import net.sf.jsqlparser.expression.operators.relational.InExpression;
import net.sf.jsqlparser.expression.operators.relational.ParenthesedExpressionList;
import net.sf.jsqlparser.schema.Column;
import net.sf.jsqlparser.schema.Table;

import java.util.List;
import java.util.Set;
import java.util.function.Supplier;

public final class WarehouseRowPermission implements MultiDataPermissionHandler {
    private final ThreadLocal<Set<Warehouse>> warehouseScope = new ThreadLocal<>();

    public <T> T withWarehouses(Set<Warehouse> allowed, Supplier<T> operation) {
        Set<Warehouse> previous = warehouseScope.get();
        warehouseScope.set(Set.copyOf(allowed));
        try {
            return operation.get();
        } finally {
            if (previous == null) {
                warehouseScope.remove();
            } else {
                warehouseScope.set(previous);
            }
        }
    }

    @Override
    public Expression getSqlSegment(Table table, Expression where, String mappedStatementId) {
        if (!"shipment_order".equalsIgnoreCase(table.getName())) {
            return null;
        }

        Set<Warehouse> allowed = warehouseScope.get();
        if (allowed == null || allowed.isEmpty()) {
            return new EqualsTo(new LongValue(1), new LongValue(0));
        }

        String qualifier = table.getAlias() == null ? table.getName() : table.getAlias().getName();
        Column warehouseCode = new Column(new Table(qualifier), "warehouse_code");
        List<StringValue> codes = allowed.stream().sorted().map(warehouse -> new StringValue(warehouse.name())).toList();
        return new InExpression(warehouseCode, new ParenthesedExpressionList<>(codes));
    }

    public enum Warehouse {
        EAST, WEST
    }
}
