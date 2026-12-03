package io.github.middlewarelab.session;

import java.security.Principal;
import java.util.Map;

import jakarta.servlet.http.HttpSession;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.boot.SpringApplication;
import org.springframework.boot.autoconfigure.SpringBootApplication;
import org.springframework.context.annotation.Bean;
import org.springframework.http.HttpStatus;
import org.springframework.security.config.annotation.web.builders.HttpSecurity;
import org.springframework.security.core.userdetails.User;
import org.springframework.security.crypto.factory.PasswordEncoderFactories;
import org.springframework.security.provisioning.InMemoryUserDetailsManager;
import org.springframework.security.web.SecurityFilterChain;
import org.springframework.security.web.authentication.HttpStatusEntryPoint;
import org.springframework.security.web.csrf.CsrfToken;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestParam;
import org.springframework.web.bind.annotation.RestController;

@SpringBootApplication
public class SessionLabApplication {
    public static void main(String[] args) {
        SpringApplication.run(SessionLabApplication.class, args);
    }

    @Bean
    InMemoryUserDetailsManager demoUser(@Value("${lab.login-password}") String password) {
        var encoder = PasswordEncoderFactories.createDelegatingPasswordEncoder();
        var buyer = User.withUsername("buyer")
                .password(encoder.encode(password))
                .roles("BUYER")
                .build();
        return new InMemoryUserDetailsManager(buyer);
    }

    @Bean
    SecurityFilterChain security(HttpSecurity http) throws Exception {
        return http
                .authorizeHttpRequests(rules -> rules.requestMatchers("/ready", "/csrf").permitAll()
                        .anyRequest().authenticated())
                .requestCache(cache -> cache.disable())
                .exceptionHandling(errors -> errors
                        .authenticationEntryPoint(new HttpStatusEntryPoint(HttpStatus.UNAUTHORIZED)))
                .formLogin(form -> form.defaultSuccessUrl("/order-draft", true).permitAll())
                .build();
    }
}

@RestController
class OrderDraftController {
    private static final String QUANTITY = "draftQuantity";
    private final String instance;

    OrderDraftController(@Value("${lab.instance}") String instance) {
        this.instance = instance;
    }

    @GetMapping("/ready")
    String ready() {
        return instance;
    }

    @GetMapping("/csrf")
    Map<String, String> csrf(CsrfToken token) {
        return Map.of("header", token.getHeaderName(), "token", token.getToken());
    }

    @GetMapping("/order-draft")
    Draft draft(Principal principal, HttpSession session) {
        var quantity = (Integer) session.getAttribute(QUANTITY);
        return new Draft(instance, principal.getName(), quantity == null ? 0 : quantity);
    }

    @PostMapping("/order-draft")
    Draft update(Principal principal, HttpSession session, @RequestParam int quantity) {
        session.setAttribute(QUANTITY, quantity);
        return draft(principal, session);
    }

    record Draft(String instance, String buyer, int quantity) {}
}
