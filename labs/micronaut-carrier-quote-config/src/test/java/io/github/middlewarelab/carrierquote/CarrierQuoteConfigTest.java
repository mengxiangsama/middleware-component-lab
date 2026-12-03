package io.github.middlewarelab.carrierquote;

import io.micronaut.context.ApplicationContext;
import io.micronaut.context.exceptions.DependencyInjectionException;
import io.micronaut.context.exceptions.NoSuchBeanException;
import io.micronaut.inject.qualifiers.Qualifiers;
import org.junit.jupiter.api.Test;

import java.util.Map;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertNotSame;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;

class CarrierQuoteConfigTest {
    @Test
    void createsIsolatedNamedClientsAndAppliesOnlyTheMissingDefault() {
        Map<String, Object> properties = Map.of(
                "shipping.carriers.express.base-fee-cents", "950",
                "shipping.carriers.express.per-kilogram-cents", "180",
                "shipping.carriers.economy.base-fee-cents", "450");

        try (ApplicationContext context = start(properties)) {
            assertEquals(2, context.getBeansOfType(CarrierQuoteSettings.class).size());
            assertEquals(2, context.getBeansOfType(CarrierQuoteClient.class).size());

            var express = client(context, "express");
            var economy = client(context, "economy");
            assertNotSame(express, economy);
            assertEquals(new CarrierQuoteClient.Quote("express", 1310), express.quote(2));
            assertEquals(new CarrierQuoteClient.Quote("economy", 600), economy.quote(2));
            assertThrows(NoSuchBeanException.class, () -> client(context, "unknown"));
            System.out.printf("2 kg quote: express=%d cents, economy=%d cents%n",
                    express.quote(2).cents(), economy.quote(2).cents());
        }
    }

    @Test
    void rejectsAClientWithoutItsRequiredBaseFee() {
        Map<String, Object> properties = Map.of(
                "shipping.carriers.express.base-fee-cents", "950",
                "shipping.carriers.incomplete.per-kilogram-cents", "180");

        try (ApplicationContext context = start(properties)) {
            assertEquals(new CarrierQuoteClient.Quote("express", 1100), client(context, "express").quote(2));
            var error = assertThrows(DependencyInjectionException.class, () -> client(context, "incomplete"));
            assertTrue(error.getMessage().contains("shipping.carriers.incomplete.base-fee-cents"), error.getMessage());
            System.out.println("Missing required property: shipping.carriers.incomplete.base-fee-cents");
        }
    }

    private static ApplicationContext start(Map<String, Object> properties) {
        return ApplicationContext.builder()
                .environmentPropertySource(false)
                .properties(properties)
                .start();
    }

    private static CarrierQuoteClient client(ApplicationContext context, String carrier) {
        return context.getBean(CarrierQuoteClient.class, Qualifiers.byName(carrier));
    }
}
