import java.nio.charset.CharacterCodingException;
import java.nio.charset.StandardCharsets;
import java.util.List;
import java.util.Map;

class VerifyTitle {
    private static void check(boolean ok) {
        if (!ok) throw new AssertionError();
    }

    private static void reject(String code, String name, int budget) throws Exception {
        try {
            WarehouseTitle.prepare(List.of(new WarehouseTitle.Warehouse("A001", "A"),
                    new WarehouseTitle.Warehouse(code, name)), budget);
            throw new AssertionError("accepted invalid second warehouse");
        } catch (IllegalArgumentException expected) {
            // No partial directory is returned to the caller.
        }
    }

    public static void main(String[] args) throws Exception {
        var east = new WarehouseTitle.Warehouse("A001", "上海中心仓东");
        var west = new WarehouseTitle.Warehouse("A002", "上海中心仓西");
        check(LabelPrefix.fit(east.name(), 16).equals("上海中心仓"));
        check(LabelPrefix.fit(west.name(), 16).equals("上海中心仓"));
        var pair = List.of(east, west);
        var batch = WarehouseTitle.prepare(pair, 16);
        check(batch.equals(Map.of("A001", "[A001] 上海中", "A002", "[A002] 上海中")));
        check(batch.equals(WarehouseTitle.prepare(List.of(west, east), 16)));
        for (String value : batch.values()) check(value.getBytes(StandardCharsets.UTF_8).length == 16);
        System.out.println("name only: 上海中心仓 x2; 16 bytes: [A001] 上海中 / [A002] 上海中");

        String emoji = "👩🏽‍💻";
        var special = new WarehouseTitle.Warehouse("B001", emoji + "仓");
        reject("B001", special.name(), 21);
        check(WarehouseTitle.prepare(List.of(special), 22).get("B001").equals("[B001] " + emoji));
        var shortName = new WarehouseTitle.Warehouse("B001", "东仓");
        check(WarehouseTitle.prepare(List.of(east, shortName), 21).get("B001").equals("[B001] 东仓"));
        System.out.println("21 bytes: rejected; approved short name: [B001] 东仓; 22 bytes: full emoji");

        reject("A001", "西", 16);
        reject("a002", "西", 16);
        reject("B001", "仓\n库", 16);
        reject("B001", "   ", 16);
        try {
            WarehouseTitle.prepare(List.of(new WarehouseTitle.Warehouse("B001", "东仓\uD800")), 10);
            throw new AssertionError("malformed tail accepted");
        } catch (CharacterCodingException expected) {
            System.out.println("PASS reordered retry, duplicate/invalid code, newline, blank and malformed tail");
        }
    }
}
