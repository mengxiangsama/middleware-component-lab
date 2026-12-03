package io.github.middlewarelab.jooq;

import org.jooq.DSLContext;
import org.jooq.Field;
import org.jooq.Table;

import java.util.List;

import static org.jooq.Records.mapping;
import static org.jooq.impl.DSL.field;
import static org.jooq.impl.DSL.multiset;
import static org.jooq.impl.DSL.name;
import static org.jooq.impl.DSL.select;
import static org.jooq.impl.DSL.table;

public final class ShipmentMultiset {
    private static final Table<?> SHIPMENTS = table(name("shipments")).as("s");
    private static final Field<Long> SHIPMENT_ID = field(name("s", "id"), Long.class);
    private static final Field<String> WAREHOUSE = field(name("s", "warehouse"), String.class);

    private static final Table<?> LINES = table(name("shipment_lines")).as("l");
    private static final Field<Long> LINE_ID = field(name("l", "id"), Long.class);
    private static final Field<Long> LINE_SHIPMENT_ID = field(name("l", "shipment_id"), Long.class);
    private static final Field<Integer> SORT_ORDER = field(name("l", "sort_order"), Integer.class);
    private static final Field<String> SKU = field(name("l", "sku"), String.class);
    private static final Field<Integer> QUANTITY = field(name("l", "quantity"), Integer.class);

    private final DSLContext database;

    public ShipmentMultiset(DSLContext database) {
        this.database = database;
    }

    public List<Shipment> findShipments() {
        Field<List<Line>> lines = multiset(
                select(SKU, QUANTITY)
                        .from(LINES)
                        .where(LINE_SHIPMENT_ID.eq(SHIPMENT_ID))
                        .orderBy(SORT_ORDER.asc(), LINE_ID.asc())
        ).convertFrom(result -> result.map(mapping(Line::new)));

        return database.select(SHIPMENT_ID, WAREHOUSE, lines)
                .from(SHIPMENTS)
                .orderBy(SHIPMENT_ID.asc())
                .fetch(mapping(Shipment::new));
    }

    public record Shipment(long id, String warehouse, List<Line> lines) {
    }

    public record Line(String sku, int quantity) {
    }
}
