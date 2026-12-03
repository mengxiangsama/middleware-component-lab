package io.github.middlewarelab.tracking;

import java.net.URI;

public final class TrackingNotFoundException extends RuntimeException {
    private final URI requestUri;

    public TrackingNotFoundException(URI requestUri) {
        super("Shipment tracking not found: " + requestUri);
        this.requestUri = requestUri;
    }

    public URI requestUri() {
        return requestUri;
    }
}
