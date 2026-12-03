package io.github.middlewarelab.datapermission;

import org.apache.ibatis.annotations.Arg;
import org.apache.ibatis.annotations.ConstructorArgs;
import org.apache.ibatis.annotations.Select;

import java.util.List;

public interface ShipmentMapper {
    @ConstructorArgs({
            @Arg(column = "id", javaType = long.class, id = true),
            @Arg(column = "warehouse_code", javaType = String.class),
            @Arg(column = "warehouse_name", javaType = String.class)
    })
    @Select("""
            SELECT s.id, s.warehouse_code, w.display_name AS warehouse_name
            FROM shipment_order s
            JOIN warehouse w ON w.warehouse_code = s.warehouse_code
            WHERE s.status IN ('READY', 'PACKING')
            ORDER BY s.id
            """)
    List<ShipmentRow> findDispatchable();

    record ShipmentRow(long id, String warehouseCode, String warehouseName) {
    }
}
