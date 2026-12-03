package io.github.middlewarelab.icu;

import java.util.Collection;
import java.util.Comparator;
import java.util.List;

import com.ibm.icu.text.Collator;
import com.ibm.icu.util.ULocale;

public final class WarehouseDirectory {
    private static final Collator PINYIN = Collator.getInstance(ULocale.forLanguageTag("zh-Hans-u-co-pinyin"))
            .freeze();
    private static final Comparator<Warehouse> ORDER = Comparator
            .comparing(Warehouse::name, PINYIN::compare)
            .thenComparing(Warehouse::id);

    private WarehouseDirectory() {
    }

    public record Warehouse(String id, String name) {
    }

    public static List<Warehouse> page(Collection<Warehouse> snapshot, int offset, int pageSize) {
        return snapshot.stream().sorted(ORDER).skip(offset).limit(pageSize).toList();
    }
}
