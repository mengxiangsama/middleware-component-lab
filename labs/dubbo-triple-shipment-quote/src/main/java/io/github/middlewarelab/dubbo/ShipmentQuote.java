package io.github.middlewarelab.dubbo;

import java.io.Serializable;

public record ShipmentQuote(String warehouse, int cartons, long feeFen) implements Serializable {
}
