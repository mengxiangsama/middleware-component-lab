package io.github.middlewarelab.tracking;

import org.springframework.http.HttpStatus;
import org.springframework.http.client.SimpleClientHttpRequestFactory;
import org.springframework.web.client.RestClient;
import org.springframework.web.client.support.RestClientAdapter;
import org.springframework.web.service.invoker.HttpServiceProxyFactory;

import java.net.URI;
import java.time.Duration;

public final class ShipmentTrackingClients {
    private ShipmentTrackingClients() {
    }

    public static ShipmentTrackingClient create(URI baseUrl) {
        SimpleClientHttpRequestFactory requestFactory = new SimpleClientHttpRequestFactory();
        requestFactory.setConnectTimeout(Duration.ofSeconds(5));
        requestFactory.setReadTimeout(Duration.ofSeconds(5));

        RestClient client = RestClient.builder()
                .baseUrl(baseUrl)
                .requestFactory(requestFactory)
                .defaultStatusHandler(
                        status -> status.value() == HttpStatus.NOT_FOUND.value(),
                        (request, response) -> {
                            throw new TrackingNotFoundException(request.getURI());
                        }
                )
                .build();

        return HttpServiceProxyFactory.builderFor(RestClientAdapter.create(client))
                .build()
                .createClient(ShipmentTrackingClient.class);
    }
}
