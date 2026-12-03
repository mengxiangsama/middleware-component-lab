package io.github.middlewarelab.invoicemoney;

import org.javamoney.moneta.Money;

import javax.money.CurrencyUnit;
import javax.money.Monetary;
import javax.money.MonetaryAmount;
import javax.money.MonetaryRounding;
import javax.money.RoundingQueryBuilder;
import java.math.RoundingMode;
import java.util.List;

public final class ShipmentInvoice {
    private ShipmentInvoice() {
    }

    public static MonetaryAmount total(CurrencyUnit currency, List<? extends MonetaryAmount> charges) {
        MonetaryAmount subtotal = Money.of(0, currency);
        for (MonetaryAmount charge : charges) {
            subtotal = subtotal.add(charge);
        }
        return subtotal.with(invoiceRounding(currency));
    }

    static MonetaryRounding invoiceRounding(CurrencyUnit currency) {
        return Monetary.getRounding(RoundingQueryBuilder.of()
                .setCurrency(currency)
                .set(RoundingMode.HALF_UP)
                .build());
    }
}
