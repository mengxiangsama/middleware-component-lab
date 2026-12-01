package io.github.middlewarelab.jooq;

import org.jooq.DSLContext;
import org.jooq.Field;
import org.jooq.Records;
import org.jooq.Table;
import org.jooq.impl.DSL;

import java.time.OffsetDateTime;
import java.util.List;

public final class OrderHistory {
    static final Table<?> ORDERS = DSL.table(DSL.name("purchase_orders"));
    static final Field<Long> ID = DSL.field(DSL.name("id"), Long.class);
    static final Field<OffsetDateTime> CREATED_AT = DSL.field(DSL.name("created_at"), OffsetDateTime.class);

    private final DSLContext database;

    public OrderHistory(DSLContext database) {
        this.database = database;
    }

    public List<OrderSummary> firstPage(int pageSize) {
        return database.select(ID, CREATED_AT)
                .from(ORDERS)
                .orderBy(CREATED_AT.desc(), ID.desc())
                .limit(pageSize)
                .fetch(Records.mapping(OrderSummary::new));
    }

    public List<OrderSummary> pageAfter(OrderSummary lastOrder, int pageSize) {
        return database.select(ID, CREATED_AT)
                .from(ORDERS)
                .orderBy(CREATED_AT.desc(), ID.desc())
                .seek(lastOrder.createdAt(), lastOrder.id())
                .limit(pageSize)
                .fetch(Records.mapping(OrderSummary::new));
    }

    public record OrderSummary(long id, OffsetDateTime createdAt) {
    }
}
