package io.github.middlewarelab.archunitshipment;

import com.tngtech.archunit.core.importer.ClassFileImporter;
import com.tngtech.archunit.lang.ArchRule;
import io.github.middlewarelab.archunitshipment.regression.application.DirectShipmentLookup;
import io.github.middlewarelab.archunitshipment.shipment.application.FindShipmentStatus;
import io.github.middlewarelab.archunitshipment.shipment.domain.ShipmentStatusSource;
import io.github.middlewarelab.archunitshipment.shipment.persistence.InMemoryShipmentStatus;
import io.github.middlewarelab.archunitshipment.shipment.web.ShipmentStatusEndpoint;
import org.junit.jupiter.api.Test;

import static com.tngtech.archunit.library.Architectures.layeredArchitecture;
import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;

class ShipmentLayeringTest {
    private static final ArchRule LAYERS = layeredArchitecture()
            .consideringOnlyDependenciesInLayers()
            .layer("Web").definedBy("..web..")
            .layer("Application").definedBy("..application..")
            .layer("Domain").definedBy("..domain..")
            .layer("Persistence").definedBy("..persistence..")
            .whereLayer("Web").mayNotBeAccessedByAnyLayer()
            .whereLayer("Application").mayOnlyBeAccessedByLayers("Web")
            .whereLayer("Domain").mayOnlyBeAccessedByLayers("Application", "Persistence")
            .whereLayer("Persistence").mayNotBeAccessedByAnyLayer();

    @Test
    void acceptsTheUseCaseThatDependsOnTheDomainPort() {
        var applicationClasses = new ClassFileImporter()
                .importPackages("io.github.middlewarelab.archunitshipment.shipment");

        LAYERS.check(applicationClasses);
        var endpoint = new ShipmentStatusEndpoint(new FindShipmentStatus(new InMemoryShipmentStatus()));
        assertEquals("READY", endpoint.get(42L));
        System.out.println("Shipment classes satisfy package boundaries; shipment 42 is READY.");
    }

    @Test
    void rejectsAnApplicationClassCallingAPersistenceImplementationDirectly() {
        var regressionClasses = new ClassFileImporter().importClasses(
                ShipmentStatusEndpoint.class, FindShipmentStatus.class,
                ShipmentStatusSource.class, InMemoryShipmentStatus.class, DirectShipmentLookup.class);

        var failure = assertThrows(AssertionError.class, () -> LAYERS.check(regressionClasses));
        var origin = DirectShipmentLookup.class.getName() + ".find(long)";
        var target = InMemoryShipmentStatus.class.getName() + ".statusOf(long)";
        assertTrue(failure.getMessage().contains("Method <" + origin + "> calls method <" + target + ">"),
                failure::getMessage);
        System.out.println("Rejected dependency: " + origin + " -> " + target);
    }
}
