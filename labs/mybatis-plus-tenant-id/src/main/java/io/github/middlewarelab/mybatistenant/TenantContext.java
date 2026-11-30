package io.github.middlewarelab.mybatistenant;

import java.util.function.Supplier;

final class TenantContext {
    private static final ThreadLocal<Long> CURRENT = new ThreadLocal<>();

    private TenantContext() {
    }

    static <T> T withTenant(long tenantId, Supplier<T> operation) {
        if (tenantId <= 0) {
            throw new IllegalArgumentException("Tenant ID must be positive");
        }

        Long previous = CURRENT.get();
        CURRENT.set(tenantId);
        try {
            return operation.get();
        } finally {
            if (previous == null) {
                CURRENT.remove();
            } else {
                CURRENT.set(previous);
            }
        }
    }

    static long requireTenantId() {
        Long tenantId = CURRENT.get();
        if (tenantId == null) {
            throw new IllegalStateException("Tenant context is required");
        }
        return tenantId;
    }
}
