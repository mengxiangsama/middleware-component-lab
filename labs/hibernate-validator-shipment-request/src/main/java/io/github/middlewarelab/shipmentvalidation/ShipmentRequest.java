package io.github.middlewarelab.shipmentvalidation;

import jakarta.validation.Valid;
import jakarta.validation.constraints.NotBlank;
import jakarta.validation.constraints.NotNull;
import jakarta.validation.constraints.Pattern;
import jakarta.validation.groups.ConvertGroup;

public record ShipmentRequest(
        @NotBlank(groups = OnCreate.class)
        @Pattern(regexp = "\\+[1-9][0-9]{7,14}", groups = {OnCreate.class, OnPatch.class})
        String phone,

        @NotNull(groups = OnCreate.class)
        @Valid
        @ConvertGroup(from = OnCreate.class, to = AddressOnCreate.class)
        @ConvertGroup(from = OnPatch.class, to = AddressOnPatch.class)
        Address address
) {
    public interface OnCreate {
    }

    public interface OnPatch {
    }

    public interface AddressOnCreate {
    }

    public interface AddressOnPatch {
    }

    public record Address(
            @NotBlank(groups = AddressOnCreate.class)
            String street,

            @NotBlank(groups = AddressOnCreate.class)
            @Pattern(regexp = "[0-9]{5}", groups = {AddressOnCreate.class, AddressOnPatch.class})
            String zipCode
    ) {
    }
}
