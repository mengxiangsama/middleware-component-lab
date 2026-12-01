package io.github.middlewarelab.wiremock;

import com.github.tomakehurst.wiremock.WireMockServer;
import com.github.tomakehurst.wiremock.http.RequestMethod;
import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.params.ParameterizedTest;
import org.junit.jupiter.params.provider.CsvSource;

import java.net.URI;
import java.util.List;

import static com.github.tomakehurst.wiremock.client.WireMock.aResponse;
import static com.github.tomakehurst.wiremock.client.WireMock.post;
import static com.github.tomakehurst.wiremock.client.WireMock.urlEqualTo;
import static com.github.tomakehurst.wiremock.core.WireMockConfiguration.options;
import static com.github.tomakehurst.wiremock.stubbing.Scenario.STARTED;
import static org.junit.jupiter.api.Assertions.assertEquals;

class ShipmentClientTest {
    private static final String PATH = "/waybills";
    private static final String KEY = "shipment-101";
    private static final String REQUEST_BODY = "{\"shipmentId\":\"shipment-101\"}";
    private static final String WAYBILL_BODY = "{\"waybillId\":\"WB-101\"}";
    private static final String ERROR_BODY = "{\"error\":\"upstream-rejected\"}";

    private WireMockServer wireMock;
    private ShipmentClient client;

    @BeforeEach
    void startWireMock() {
        wireMock = new WireMockServer(options().bindAddress("127.0.0.1").dynamicPort());
        wireMock.start();
        client = new ShipmentClient(URI.create(wireMock.baseUrl()));
    }

    @AfterEach
    void stopWireMock() {
        if (wireMock != null) {
            wireMock.stop();
        }
    }

    @Test
    void retries503WithTheSameKeyAndBody() throws Exception {
        String scenario = "waybill allocation";
        String recovered = "recovered";
        wireMock.stubFor(post(urlEqualTo(PATH)).inScenario(scenario)
                .whenScenarioStateIs(STARTED)
                .willSetStateTo(recovered)
                .willReturn(aResponse().withStatus(503).withBody(ERROR_BODY)));
        wireMock.stubFor(post(urlEqualTo(PATH)).inScenario(scenario)
                .whenScenarioStateIs(recovered)
                .willReturn(aResponse().withStatus(201)
                        .withHeader("Content-Type", "application/json")
                        .withBody(WAYBILL_BODY)));

        var response = client.allocateWaybill(KEY, REQUEST_BODY);

        assertEquals(201, response.statusCode());
        assertEquals(WAYBILL_BODY, response.body());
        assertEquals(List.of(201, 503), verifyRequests(2));
        System.out.println("WireMock 503 then 201: 2 POST requests with the same idempotency key and body, waybill WB-101");
    }

    @ParameterizedTest
    @CsvSource({"400, 1", "503, 2"})
    void returnsFinalErrorWithTheExpectedNumberOfRequests(int status, int expectedRequests) throws Exception {
        wireMock.stubFor(post(urlEqualTo(PATH)).willReturn(aResponse().withStatus(status).withBody(ERROR_BODY)));

        var response = client.allocateWaybill(KEY, REQUEST_BODY);

        assertEquals(status, response.statusCode());
        assertEquals(ERROR_BODY, response.body());
        assertEquals(java.util.Collections.nCopies(expectedRequests, status), verifyRequests(expectedRequests));
        System.out.printf("WireMock persistent %d: %d POST request(s), final status %d%n",
                status, expectedRequests, response.statusCode());
    }

    private List<Integer> verifyRequests(int expectedRequests) {
        var events = wireMock.getAllServeEvents();
        assertEquals(expectedRequests, events.size());
        for (var event : events) {
            var request = event.getRequest();
            assertEquals(RequestMethod.POST, request.getMethod());
            assertEquals(PATH, request.getUrl());
            assertEquals("application/json", request.getHeader("Content-Type"));
            assertEquals(List.of(KEY), request.getHeaders().getHeader("Idempotency-Key").values());
            assertEquals(REQUEST_BODY, request.getBodyAsString());
        }
        return events.stream().map(event -> event.getResponse().getStatus()).sorted().toList();
    }
}
