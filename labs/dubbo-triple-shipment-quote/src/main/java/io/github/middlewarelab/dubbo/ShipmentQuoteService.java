package io.github.middlewarelab.dubbo;

public interface ShipmentQuoteService {
    ShipmentQuote quote(String warehouse, int cartons);
}
