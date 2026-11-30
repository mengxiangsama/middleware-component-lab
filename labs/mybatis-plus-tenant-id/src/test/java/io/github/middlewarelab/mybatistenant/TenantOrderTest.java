package io.github.middlewarelab.mybatistenant;

import org.junit.jupiter.api.Test;
import org.mybatis.spring.MyBatisSystemException;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.jdbc.core.JdbcTemplate;

import java.util.List;

import static io.github.middlewarelab.mybatistenant.TenantContext.withTenant;
import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertInstanceOf;
import static org.junit.jupiter.api.Assertions.assertNotEquals;
import static org.junit.jupiter.api.Assertions.assertNotNull;
import static org.junit.jupiter.api.Assertions.assertNull;
import static org.junit.jupiter.api.Assertions.assertThrows;

@SpringBootTest(webEnvironment = SpringBootTest.WebEnvironment.NONE,
        properties = "logging.level.io.github.middlewarelab.mybatistenant.TenantOrderMapper=DEBUG")
class TenantOrderTest {
    @Autowired
    private TenantOrderMapper mapper;

    @Autowired
    private JdbcTemplate jdbc;

    @Test
    void assignsOrderIdsAndScopesDatabaseOperations() {
        Long firstId = placeOrder(101L, "Tenant A shipment");
        Long secondId = placeOrder(202L, "Tenant B shipment");
        assertNotEquals(firstId, secondId);
        assertEquals(101L, storedTenant(firstId));
        assertEquals(202L, storedTenant(secondId));

        assertEquals(List.of(firstId), orderIds(101L));
        assertEquals(List.of(secondId), orderIds(202L));
        assertNull(withTenant(202L, () -> mapper.selectById(firstId)));
        int foreignUpdate = withTenant(202L, () -> changeDescription(firstId, "Foreign edit"));
        int foreignDelete = withTenant(202L, () -> mapper.deleteById(firstId));
        assertEquals(0, foreignUpdate);
        assertEquals(0, foreignDelete);
        assertEquals("Tenant A shipment", withTenant(101L, () -> mapper.selectById(firstId)).getDescription());

        int ownUpdate = withTenant(101L, () -> changeDescription(firstId, "Shipment dispatched"));
        assertEquals(1, ownUpdate);
        assertEquals("Shipment dispatched", withTenant(101L, () -> mapper.selectById(firstId)).getDescription());

        var missingTenant = assertThrows(MyBatisSystemException.class, () -> mapper.selectList(null));
        var cause = assertInstanceOf(IllegalStateException.class, missingTenant.getMostSpecificCause());
        assertEquals("Tenant context is required", cause.getMessage());
        System.out.printf("Generated IDs: tenant 101=%d, tenant 202=%d%n", firstId, secondId);
        System.out.printf("Foreign tenant rows: update=%d, delete=%d; own tenant update=%d%n",
                foreignUpdate, foreignDelete, ownUpdate);
        System.out.printf("Unscoped order query rejected: %s%n", cause.getMessage());
    }

    @Test
    void restoresTenantAfterAnException() {
        withTenant(101L, () -> {
            assertThrows(IllegalArgumentException.class, () -> withTenant(202L, () -> {
                assertEquals(202L, TenantContext.requireTenantId());
                throw new IllegalArgumentException("Simulated request failure");
            }));
            assertEquals(101L, TenantContext.requireTenantId());
            return null;
        });
        assertThrows(IllegalStateException.class, TenantContext::requireTenantId);
    }

    private Long placeOrder(long tenantId, String description) {
        return withTenant(tenantId, () -> {
            var order = new TenantOrder(description);
            assertNull(order.getId());
            assertEquals(1, mapper.insert(order));
            assertNotNull(order.getId());
            return order.getId();
        });
    }

    private Long storedTenant(Long id) {
        return jdbc.queryForObject("SELECT tenant_id FROM tenant_orders WHERE id = ?", Long.class, id);
    }

    private List<Long> orderIds(long tenantId) {
        return withTenant(tenantId, () -> mapper.selectList(null).stream().map(TenantOrder::getId).toList());
    }

    private int changeDescription(Long id, String description) {
        var order = new TenantOrder(description);
        order.setId(id);
        return mapper.updateById(order);
    }
}
