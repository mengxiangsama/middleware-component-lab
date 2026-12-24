import java.nio.charset.CharacterCodingException;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;

final class WarehouseTitle {
    record Warehouse(String code, String name) {}

    // Build the entire directory before handing anything to the label writer.
    static Map<String, String> prepare(List<Warehouse> directory, int bytes)
            throws CharacterCodingException {
        if (directory.isEmpty() || bytes <= 7) {
            throw new IllegalArgumentException("need warehouses and room for a name");
        }
        var titles = new LinkedHashMap<String, String>();
        for (Warehouse warehouse : directory) {
            String code = warehouse.code();
            if (!code.matches("[A-Z][0-9]{3}") || titles.containsKey(code)) {
                throw new IllegalArgumentException("invalid or repeated warehouse code");
            }
            String name = warehouse.name();
            if (name.codePoints().anyMatch(cp -> Character.isISOControl(cp)
                    || cp == 0x2028 || cp == 0x2029)) {
                throw new IllegalArgumentException("single-line names required");
            }
            String prefix = "[" + code + "] "; // seven ASCII bytes
            String kept = LabelPrefix.fit(name, bytes - prefix.length());
            if (kept.isBlank()) {
                throw new IllegalArgumentException("approve a shorter name");
            }
            titles.put(code, prefix + kept);
        }
        return Map.copyOf(titles);
    }
}
