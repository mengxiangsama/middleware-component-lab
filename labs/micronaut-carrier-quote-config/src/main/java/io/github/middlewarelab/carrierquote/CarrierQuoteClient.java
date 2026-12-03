package io.github.middlewarelab.carrierquote;

import io.micronaut.context.annotation.EachBean;
import io.micronaut.context.annotation.Parameter;

@EachBean(CarrierQuoteSettings.class)
public final class CarrierQuoteClient {
    private final CarrierQuoteSettings settings;

    public CarrierQuoteClient(@Parameter CarrierQuoteSettings settings) {
        this.settings = settings;
    }

    public Quote quote(int kilograms) {
        if (kilograms <= 0) {
            throw new IllegalArgumentException("Weight must be positive");
        }
        long cents = settings.baseFeeCents() + (long) kilograms * settings.perKilogramCents();
        return new Quote(settings.carrier(), cents);
    }

    public record Quote(String carrier, long cents) {
    }
}
