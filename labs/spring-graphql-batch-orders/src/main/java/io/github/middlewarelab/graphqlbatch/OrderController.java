package io.github.middlewarelab.graphqlbatch;

import java.util.List;
import java.util.Map;
import java.util.function.Function;
import java.util.stream.Collectors;

import org.springframework.graphql.data.method.annotation.BatchMapping;
import org.springframework.graphql.data.method.annotation.QueryMapping;
import org.springframework.jdbc.core.simple.JdbcClient;
import org.springframework.stereotype.Controller;

@Controller
class OrderController {
    private final JdbcClient jdbc;

    OrderController(JdbcClient jdbc) {
        this.jdbc = jdbc;
    }

    @QueryMapping
    List<Order> orders() {
        return jdbc.sql("SELECT id, warehouse_id FROM shipment_order ORDER BY id")
                .query(Order.class)
                .list();
    }

    @BatchMapping(typeName = "Order", field = "warehouse")
    Map<Order, Warehouse> warehouse(List<Order> orders) {
        var warehouseIds = orders.stream().map(Order::warehouseId).distinct().toList();
        var byId = jdbc.sql("SELECT id, name FROM warehouse WHERE id IN (:ids)")
                .param("ids", warehouseIds)
                .query(Warehouse.class)
                .list().stream()
                .collect(Collectors.toMap(Warehouse::id, Function.identity()));
        return orders.stream().collect(Collectors.toMap(
                Function.identity(), order -> byId.get(order.warehouseId())));
    }

    record Order(int id, int warehouseId) {}

    record Warehouse(int id, String name) {}
}
