package io.github.middlewarelab.shipmentvalidation;

import io.github.middlewarelab.shipmentvalidation.ShipmentRequest.Address;
import io.github.middlewarelab.shipmentvalidation.ShipmentRequest.OnCreate;
import io.github.middlewarelab.shipmentvalidation.ShipmentRequest.OnPatch;
import jakarta.validation.Validation;
import jakarta.validation.Validator;
import jakarta.validation.ValidatorFactory;
import jakarta.validation.constraints.NotBlank;
import jakarta.validation.constraints.NotNull;
import jakarta.validation.constraints.Pattern;
import org.junit.jupiter.api.AfterAll;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.TestInstance;

import java.lang.annotation.Annotation;
import java.util.Set;
import java.util.stream.Collectors;

import static org.junit.jupiter.api.Assertions.assertEquals;

@TestInstance(TestInstance.Lifecycle.PER_CLASS)
class ShipmentRequestTest {
    private final ValidatorFactory factory = Validation.buildDefaultValidatorFactory();
    private final Validator validator = factory.getValidator();

    @AfterAll
    void closeFactory() {
        factory.close();
    }

    @Test
    void requiresPhoneAndAddressForCreateButAllowsBothToBeOmittedForPatch() {
        var request = new ShipmentRequest(null, null);

        assertViolations(request, OnCreate.class,
                new Violation("phone", NotBlank.class),
                new Violation("address", NotNull.class));
        assertViolations(request, OnPatch.class);
    }

    @Test
    void validatesTheSuppliedPhoneAndNestedZipOnPatch() {
        var request = new ShipmentRequest("555abc", new Address(null, "02X39"));

        assertViolations(request, OnPatch.class,
                new Violation("phone", Pattern.class),
                new Violation("address.zipCode", Pattern.class));
    }

    @Test
    void allowsAValidZipToBePatchedWithoutPhoneOrStreet() {
        assertViolations(new ShipmentRequest(null, new Address(null, "02139")), OnPatch.class);
    }

    @Test
    void cascadesRequiredAddressFieldsOnCreate() {
        assertViolations(new ShipmentRequest("+12025550123", new Address(null, null)), OnCreate.class,
                new Violation("address.street", NotBlank.class),
                new Violation("address.zipCode", NotBlank.class));
        assertViolations(new ShipmentRequest("+12025550123", new Address("Example Street", "02139")),
                OnCreate.class);
    }

    private void assertViolations(ShipmentRequest request, Class<?> group, Violation... expected) {
        var actual = validator.validate(request, group).stream()
                .map(violation -> new Violation(violation.getPropertyPath().toString(),
                        violation.getConstraintDescriptor().getAnnotation().annotationType()))
                .collect(Collectors.toSet());

        assertEquals(Set.of(expected), actual);
        var paths = actual.stream()
                .map(error -> error.path() + " @" + error.annotation().getSimpleName())
                .sorted()
                .toList();
        System.out.printf("%s violations=%s%n", group.getSimpleName(), paths);
    }

    private record Violation(String path, Class<? extends Annotation> annotation) {
    }
}
