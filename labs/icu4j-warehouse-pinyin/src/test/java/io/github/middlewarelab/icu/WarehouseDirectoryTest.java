package io.github.middlewarelab.icu;

import java.util.ArrayList;
import java.util.Collections;
import java.util.List;

import com.ibm.icu.util.VersionInfo;
import io.github.middlewarelab.icu.WarehouseDirectory.Warehouse;
import org.junit.jupiter.api.Test;

import static org.junit.jupiter.api.Assertions.assertEquals;

class WarehouseDirectoryTest {
    @Test
    void pagesSortByPinyinAndBreakNameTiesByWarehouseId() {
        List<Warehouse> snapshot = List.of(
                new Warehouse("wh-sh", "上海仓"),
                new Warehouse("wh-bj-2", "北京仓"),
                new Warehouse("wh-hz", "杭州仓"),
                new Warehouse("wh-aq", "安庆仓"),
                new Warehouse("wh-gz", "广州仓"),
                new Warehouse("wh-bj-1", "北京仓"));

        List<List<String>> expected = List.of(
                List.of("wh-aq", "wh-bj-1"),
                List.of("wh-bj-2", "wh-gz"),
                List.of("wh-hz", "wh-sh"));

        assertEquals(expected, pageIds(snapshot));

        List<Warehouse> reversed = new ArrayList<>(snapshot);
        Collections.reverse(reversed);
        assertEquals(expected, pageIds(reversed));
        assertEquals(List.of(), WarehouseDirectory.page(reversed, 6, 2));

        System.out.printf("ICU4J %s pages: %s%n", VersionInfo.ICU_VERSION, expected);
    }

    private static List<List<String>> pageIds(List<Warehouse> snapshot) {
        return List.of(ids(snapshot, 0), ids(snapshot, 2), ids(snapshot, 4));
    }

    private static List<String> ids(List<Warehouse> snapshot, int offset) {
        return WarehouseDirectory.page(snapshot, offset, 2).stream().map(Warehouse::id).toList();
    }
}
