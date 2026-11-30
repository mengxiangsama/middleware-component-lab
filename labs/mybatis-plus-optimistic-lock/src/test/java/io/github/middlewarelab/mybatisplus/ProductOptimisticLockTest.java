package io.github.middlewarelab.mybatisplus;

import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertNotSame;

@SpringBootTest(webEnvironment = SpringBootTest.WebEnvironment.NONE,
        properties = "logging.level.io.github.middlewarelab.mybatisplus.ProductMapper=DEBUG")
class ProductOptimisticLockTest {
    @Autowired
    private ProductMapper mapper;

    @Test
    void staleSaveCannotOverwriteAnotherEditorsChanges() {
        long productId = 42L;
        assertEquals(1, mapper.insert(new Product(productId, "Wireless Mouse", "Black", 0)));

        var editorA = mapper.selectById(productId);
        var editorB = mapper.selectById(productId);
        assertNotSame(editorA, editorB);
        assertEquals(0, editorA.getVersion());
        assertEquals(0, editorB.getVersion());

        editorA.setName("Wireless Mouse V2");
        int firstSave = mapper.updateById(editorA);
        assertEquals(1, firstSave);
        var afterFirstSave = mapper.selectById(productId);
        assertEquals("Wireless Mouse V2", afterFirstSave.getName());
        assertEquals("Black", afterFirstSave.getDescription());
        assertEquals(1, afterFirstSave.getVersion());

        String intendedDescription = "USB-C receiver included";
        editorB.setDescription(intendedDescription);
        int staleSave = mapper.updateById(editorB);
        assertEquals(0, staleSave);
        assertEquals(1, editorB.getVersion());
        var afterConflict = mapper.selectById(productId);
        assertEquals("Wireless Mouse V2", afterConflict.getName());
        assertEquals("Black", afterConflict.getDescription());
        assertEquals(1, afterConflict.getVersion());
        System.out.printf("Rejected entity version=%d, persisted version after conflict=%d%n",
                editorB.getVersion(), afterConflict.getVersion());

        // Reapply only the intended change to a fresh snapshot.
        afterConflict.setDescription(intendedDescription);
        int confirmedSave = mapper.updateById(afterConflict);
        assertEquals(1, confirmedSave);
        var savedProduct = mapper.selectById(productId);
        assertEquals("Wireless Mouse V2", savedProduct.getName());
        assertEquals(intendedDescription, savedProduct.getDescription());
        assertEquals(2, savedProduct.getVersion());

        System.out.printf("Editor A updated=%d, stale editor B updated=%d, refreshed editor B updated=%d%n",
                firstSave, staleSave, confirmedSave);
        System.out.printf("Persisted name=%s, description=%s, version=%d%n",
                savedProduct.getName(), savedProduct.getDescription(), savedProduct.getVersion());
    }
}
