package io.github.middlewarelab.datapermission;

import com.baomidou.mybatisplus.core.MybatisConfiguration;
import com.baomidou.mybatisplus.core.MybatisSqlSessionFactoryBuilder;
import com.baomidou.mybatisplus.extension.plugins.MybatisPlusInterceptor;
import com.baomidou.mybatisplus.extension.plugins.inner.DataPermissionInterceptor;
import io.github.middlewarelab.datapermission.ShipmentMapper.ShipmentRow;
import io.github.middlewarelab.datapermission.WarehouseRowPermission.Warehouse;
import org.apache.ibatis.datasource.unpooled.UnpooledDataSource;
import org.apache.ibatis.logging.stdout.StdOutImpl;
import org.apache.ibatis.mapping.Environment;
import org.apache.ibatis.session.SqlSession;
import org.apache.ibatis.transaction.jdbc.JdbcTransactionFactory;
import org.h2.tools.RunScript;
import org.junit.jupiter.api.Test;

import java.io.InputStreamReader;
import java.nio.charset.StandardCharsets;
import java.sql.Connection;
import java.util.List;
import java.util.Map;
import java.util.Set;
import java.util.UUID;
import java.util.function.Consumer;

import static io.github.middlewarelab.datapermission.WarehouseRowPermission.Warehouse.EAST;
import static io.github.middlewarelab.datapermission.WarehouseRowPermission.Warehouse.WEST;
import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertThrowsExactly;

class WarehouseRowPermissionTest {
    private static final Map<String, Set<Warehouse>> WAREHOUSES_BY_EMPLOYEE = Map.of(
            "emp-east", Set.of(EAST),
            "emp-west", Set.of(WEST),
            "emp-ops", Set.of(EAST, WEST)
    );

    private final WarehouseRowPermission permissions = new WarehouseRowPermission();

    @Test
    void filtersTheSameJoinedMapperQueryByEmployeeAndDeniesAnEmptyScope() throws Exception {
        withMapper(mapper -> {
            var eastOrders = forEmployee(mapper, "emp-east");
            var westOrders = forEmployee(mapper, "emp-west");
            var bothWarehouses = forEmployee(mapper, "emp-ops");
            var unassigned = forEmployee(mapper, "emp-unassigned");
            var unscoped = mapper.findDispatchable();

            assertEquals(List.of(
                    new ShipmentRow(101, "EAST", "East Warehouse"),
                    new ShipmentRow(103, "EAST", "East Warehouse")
            ), eastOrders);
            assertEquals(List.of(new ShipmentRow(102, "WEST", "West Warehouse")), westOrders);
            assertEquals(List.of(101L, 102L, 103L), ids(bothWarehouses));
            assertEquals(List.of(), unassigned);
            assertEquals(List.of(), unscoped);
            System.out.printf("emp-east=%s, emp-west=%s, emp-ops=%s, emp-unassigned=%s, unscoped=%s%n",
                    ids(eastOrders), ids(westOrders), ids(bothWarehouses), ids(unassigned), ids(unscoped));
        });
    }

    @Test
    void restoresAnOuterScopeOnErrorAndClearsItAfterTheRequest() throws Exception {
        withMapper(mapper -> {
            permissions.withWarehouses(Set.of(EAST), () -> {
                assertThrowsExactly(IllegalStateException.class, () ->
                        permissions.withWarehouses(Set.of(WEST), () -> {
                            assertEquals(List.of(102L), ids(mapper.findDispatchable()));
                            throw new IllegalStateException("request cancelled");
                        }));
                assertEquals(List.of(101L, 103L), ids(mapper.findDispatchable()));
                return null;
            });
            assertEquals(List.of(), mapper.findDispatchable());
        });
    }

    private List<ShipmentRow> forEmployee(ShipmentMapper mapper, String employee) {
        Set<Warehouse> authorized = WAREHOUSES_BY_EMPLOYEE.getOrDefault(employee, Set.of());
        return permissions.withWarehouses(authorized, mapper::findDispatchable);
    }

    private List<Long> ids(List<ShipmentRow> orders) {
        return orders.stream().map(ShipmentRow::id).toList();
    }

    private void withMapper(Consumer<ShipmentMapper> action) throws Exception {
        var source = new UnpooledDataSource("org.h2.Driver", "jdbc:h2:mem:" + UUID.randomUUID(), "sa", "");
        try (Connection database = source.getConnection();
             InputStreamReader schema = new InputStreamReader(
                     getClass().getResourceAsStream("/shipments.sql"), StandardCharsets.UTF_8)) {
            RunScript.execute(database, schema);

            var configuration = new MybatisConfiguration();
            configuration.setEnvironment(new Environment("test", new JdbcTransactionFactory(), source));
            configuration.setLogImpl(StdOutImpl.class);
            var interceptor = new MybatisPlusInterceptor();
            interceptor.addInnerInterceptor(new DataPermissionInterceptor(permissions));
            configuration.addInterceptor(interceptor);
            configuration.addMapper(ShipmentMapper.class);

            var factory = new MybatisSqlSessionFactoryBuilder().build(configuration);
            try (SqlSession session = factory.openSession()) {
                action.accept(session.getMapper(ShipmentMapper.class));
            }
        }
    }
}
