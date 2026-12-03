package io.github.middlewarelab.invoicemoney;

import org.javamoney.moneta.Money;
import org.junit.jupiter.api.Test;

import javax.money.CurrencyUnit;
import javax.money.Monetary;
import javax.money.MonetaryAmount;
import javax.money.MonetaryException;
import java.math.BigDecimal;
import java.util.List;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;

class ShipmentInvoiceTest {
    private static final CurrencyUnit USD = Monetary.getCurrency("USD");
    private static final CurrencyUnit JPY = Monetary.getCurrency("JPY");

    @Test
    void roundsTheUsDollarInvoiceAfterAddingTheOriginalCharges() {
        var first = money("2.325", USD);
        var second = money("1.325", USD);
        MonetaryAmount invoice = ShipmentInvoice.total(USD, List.of(first, second));

        var rounding = ShipmentInvoice.invoiceRounding(USD);
        MonetaryAmount perLineTotal = first.with(rounding).add(second.with(rounding));

        assertMoney("3.65", USD, invoice);
        assertMoney("3.66", USD, perLineTotal);
        System.out.printf("USD invoice total %s, sum of rounded lines %s%n",
                invoice.getNumber().numberValueExact(BigDecimal.class),
                perLineTotal.getNumber().numberValueExact(BigDecimal.class));
    }

    @Test
    void usesTheInvoiceCurrencyScaleAndTheDeclaredHalfUpMode() {
        assertEquals(0, JPY.getDefaultFractionDigits());
        var jpyCharge = money("100.25", JPY);

        MonetaryAmount invoice = ShipmentInvoice.total(JPY, List.of(jpyCharge, jpyCharge));
        assertMoney("201", JPY, invoice);
        System.out.printf("JPY invoice rounded to %s%n", invoice.getNumber().numberValueExact(BigDecimal.class));
    }

    @Test
    void rejectsCombiningChargesInDifferentCurrencies() {
        var error = assertThrows(MonetaryException.class,
                () -> ShipmentInvoice.total(USD, List.of(money("2.325", USD), money("100.25", JPY))));
        assertTrue(error.getMessage().contains("Currency mismatch"), error.getMessage());
        System.out.println(error.getMessage());
    }

    private static Money money(String amount, CurrencyUnit currency) {
        return Money.of(new BigDecimal(amount), currency);
    }

    private static void assertMoney(String amount, CurrencyUnit currency, MonetaryAmount actual) {
        assertEquals(currency, actual.getCurrency());
        assertEquals(0, new BigDecimal(amount).compareTo(actual.getNumber().numberValueExact(BigDecimal.class)),
                actual.toString());
    }
}
