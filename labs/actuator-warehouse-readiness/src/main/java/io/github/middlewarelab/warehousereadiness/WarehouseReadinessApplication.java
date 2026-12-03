package io.github.middlewarelab.warehousereadiness;

import org.springframework.boot.SpringApplication;
import org.springframework.boot.autoconfigure.SpringBootApplication;
import org.springframework.boot.context.properties.ConfigurationProperties;
import org.springframework.boot.context.properties.EnableConfigurationProperties;
import org.springframework.boot.health.contributor.HealthIndicator;
import org.springframework.context.annotation.Bean;

import java.net.URI;
import java.time.Duration;

@SpringBootApplication
@EnableConfigurationProperties(WarehouseReadinessApplication.WarehouseGatewayProperties.class)
public class WarehouseReadinessApplication {
    public static void main(String[] args) {
        SpringApplication.run(WarehouseReadinessApplication.class, args);
    }

    @Bean
    HealthIndicator warehouseHealthIndicator(WarehouseGatewayProperties properties) {
        return new WarehouseHealthIndicator(properties.availabilityUri(), properties.timeout());
    }

    @ConfigurationProperties("warehouse.gateway")
    public record WarehouseGatewayProperties(URI availabilityUri, Duration timeout) {
    }
}
