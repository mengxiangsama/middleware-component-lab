package io.github.middlewarelab.methodsecurity;

import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.springframework.aop.support.AopUtils;
import org.springframework.context.annotation.AnnotationConfigApplicationContext;
import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Configuration;
import org.springframework.security.authentication.AuthenticationCredentialsNotFoundException;
import org.springframework.security.authentication.UsernamePasswordAuthenticationToken;
import org.springframework.security.authorization.AuthorizationDeniedException;
import org.springframework.security.config.annotation.method.configuration.EnableMethodSecurity;
import org.springframework.security.core.authority.AuthorityUtils;
import org.springframework.security.core.context.SecurityContextHolder;

import java.util.Map;
import java.util.Set;

import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertThrowsExactly;
import static org.junit.jupiter.api.Assertions.assertTrue;

class ShipmentDispatchServiceTest {
    private AnnotationConfigApplicationContext context;
    private ShipmentDispatchService dispatch;
    private DispatchLedger ledger;

    @BeforeEach
    void startContext() {
        SecurityContextHolder.clearContext();
        context = new AnnotationConfigApplicationContext(TestConfiguration.class);
        dispatch = context.getBean(ShipmentDispatchService.class);
        ledger = context.getBean(DispatchLedger.class);
        assertTrue(AopUtils.isAopProxy(dispatch), "method security must be applied to the service bean");
    }

    @AfterEach
    void closeContext() {
        SecurityContextHolder.clearContext();
        if (context != null) {
            context.close();
        }
    }

    @Test
    void employeeWithDispatchAuthorityAndWarehouseMembershipCanDispatch() {
        authenticate("east-operator", "shipment:dispatch");

        dispatch.dispatch("SHIP-101");

        assertTrue(ledger.isDispatched("SHIP-101"));
        assertFalse(ledger.isDispatched("SHIP-202"));
        System.out.println("east-operator / SHIP-101: dispatched");
    }

    @Test
    void employeeWithoutDispatchAuthorityCannotChangeTheirOwnShipment() {
        authenticate("east-viewer", "shipment:read");

        AuthorizationDeniedException failure = assertThrowsExactly(AuthorizationDeniedException.class,
                () -> dispatch.dispatch("SHIP-101"));

        assertNoDispatch();
        System.out.println("east-viewer / SHIP-101: " + failure.getClass().getSimpleName());
    }

    @Test
    void employeeWithDispatchAuthorityCannotDispatchFromAnotherWarehouse() {
        authenticate("east-operator", "shipment:dispatch");

        AuthorizationDeniedException failure = assertThrowsExactly(AuthorizationDeniedException.class,
                () -> dispatch.dispatch("SHIP-202"));

        assertNoDispatch();
        System.out.println("east-operator / SHIP-202: " + failure.getClass().getSimpleName());
    }

    @Test
    void callWithoutAuthenticationCannotChangeShipmentState() {
        AuthenticationCredentialsNotFoundException failure = assertThrowsExactly(
                AuthenticationCredentialsNotFoundException.class, () -> dispatch.dispatch("SHIP-101")
        );

        assertNoDispatch();
        System.out.println("unauthenticated / SHIP-101: " + failure.getClass().getSimpleName());
    }

    private void authenticate(String employee, String authority) {
        var securityContext = SecurityContextHolder.createEmptyContext();
        securityContext.setAuthentication(UsernamePasswordAuthenticationToken.authenticated(
                employee, null, AuthorityUtils.createAuthorityList(authority)
        ));
        SecurityContextHolder.setContext(securityContext);
    }

    private void assertNoDispatch() {
        assertFalse(ledger.isDispatched("SHIP-101"));
        assertFalse(ledger.isDispatched("SHIP-202"));
    }

    @Configuration(proxyBeanMethods = false)
    @EnableMethodSecurity
    static class TestConfiguration {
        @Bean
        DispatchLedger dispatchLedger() {
            return new DispatchLedger(Map.of("SHIP-101", "EAST", "SHIP-202", "WEST"));
        }

        @Bean
        WarehouseMembership warehouseMembership(DispatchLedger ledger) {
            return new WarehouseMembership(ledger, Map.of(
                    "east-operator", Set.of("EAST"),
                    "east-viewer", Set.of("EAST")
            ));
        }

        @Bean
        ShipmentDispatchService shipmentDispatchService(DispatchLedger ledger) {
            return new ShipmentDispatchService(ledger);
        }
    }
}
