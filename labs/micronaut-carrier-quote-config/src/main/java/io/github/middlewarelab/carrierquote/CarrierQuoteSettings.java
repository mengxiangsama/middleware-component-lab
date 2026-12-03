package io.github.middlewarelab.carrierquote;

import io.micronaut.context.annotation.ConfigurationInject;
import io.micronaut.context.annotation.EachProperty;
import io.micronaut.context.annotation.Parameter;
import io.micronaut.core.bind.annotation.Bindable;

@EachProperty("shipping.carriers")
public final class CarrierQuoteSettings {
    private final String carrier;
    private final int baseFeeCents;
    private final int perKilogramCents;

    @ConfigurationInject
    public CarrierQuoteSettings(@Parameter String carrier, int baseFeeCents,
                                @Bindable(defaultValue = "75") int perKilogramCents) {
        if (baseFeeCents < 0 || perKilogramCents < 0) {
            throw new IllegalArgumentException("Carrier fees must be nonnegative");
        }
        this.carrier = carrier;
        this.baseFeeCents = baseFeeCents;
        this.perKilogramCents = perKilogramCents;
    }

    public String carrier() {
        return carrier;
    }

    public int baseFeeCents() {
        return baseFeeCents;
    }

    public int perKilogramCents() {
        return perKilogramCents;
    }
}
