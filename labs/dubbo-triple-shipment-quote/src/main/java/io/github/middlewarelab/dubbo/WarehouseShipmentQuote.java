package io.github.middlewarelab.dubbo;

public final class WarehouseShipmentQuote implements ShipmentQuoteService {
    @Override
    public ShipmentQuote quote(String warehouse, int cartons) {
        if (cartons <= 0) {
            throw new IllegalArgumentException("cartons must be positive");
        }
        long feeFen = switch (warehouse) {
            case "EAST" -> 500 + 200L * cartons;
            case "WEST" -> 900 + 300L * cartons;
            default -> throw new IllegalArgumentException("Unknown warehouse: " + warehouse);
        };
        return new ShipmentQuote(warehouse, cartons, feeFen);
    }
}
