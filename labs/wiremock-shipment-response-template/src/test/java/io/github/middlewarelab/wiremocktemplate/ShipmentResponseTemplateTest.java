package io.github.middlewarelab.wiremocktemplate;

import com.github.tomakehurst.wiremock.WireMockServer;
import org.junit.jupiter.api.Test;

import java.io.IOException;
import java.net.URI;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.time.Duration;
import java.util.List;

import static com.github.tomakehurst.wiremock.client.WireMock.equalToJson;
import static com.github.tomakehurst.wiremock.client.WireMock.get;
import static com.github.tomakehurst.wiremock.client.WireMock.getRequestedFor;
import static com.github.tomakehurst.wiremock.client.WireMock.havingExactly;
import static com.github.tomakehurst.wiremock.client.WireMock.matching;
import static com.github.tomakehurst.wiremock.client.WireMock.okJson;
import static com.github.tomakehurst.wiremock.client.WireMock.urlEqualTo;
import static com.github.tomakehurst.wiremock.client.WireMock.urlPathTemplate;
import static com.github.tomakehurst.wiremock.core.WireMockConfiguration.options;
import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertTrue;

class ShipmentResponseTemplateTest {
    private static final String QUOTE_PATH = "/carrier/shipments/{shipmentId}/quote";
    private static final String QUOTE_TEMPLATE = """
            {
              "shipmentId": "{{request.path.shipmentId}}",
              "service": "{{request.query.service.[0]}}",
              "etaMinutes": {{#if (eq request.query.service.[0] 'EXPRESS')}}45{{else}}120{{/if}}
            }
            """;

    @Test
    void rendersOneQuoteTemplateFromMatchedPathAndQueryValues() throws Exception {
        var server = new WireMockServer(options().bindAddress("127.0.0.1").dynamicPort());
        server.start();
        try {
            server.stubFor(get(urlPathTemplate(QUOTE_PATH))
                    .withPathParam("shipmentId", matching("shipment-[0-9]{1,12}"))
                    .withQueryParam("service", havingExactly(matching("STANDARD|EXPRESS")))
                    .willReturn(okJson(QUOTE_TEMPLATE).withTransformers("response-template")));
            assertEquals(1, server.getStubMappings().size());

            var client = HttpClient.newBuilder()
                    .proxy(HttpClient.Builder.NO_PROXY)
                    .connectTimeout(Duration.ofSeconds(3))
                    .build();
            String standardPath = "/carrier/shipments/shipment-101/quote?service=STANDARD";
            String expressPath = "/carrier/shipments/shipment-202/quote?service=EXPRESS";
            String repeatedService = "/carrier/shipments/shipment-202/quote?service=OTHER&service=EXPRESS";

            var standard = getQuote(client, server, standardPath);
            var express = getQuote(client, server, expressPath);
            var unmatched = getQuote(client, server, repeatedService);

            assertQuote(standard, """
                    {"shipmentId":"shipment-101","service":"STANDARD","etaMinutes":120}
                    """);
            assertQuote(express, """
                    {"shipmentId":"shipment-202","service":"EXPRESS","etaMinutes":45}
                    """);
            assertEquals(404, unmatched.statusCode());

            server.verify(1, getRequestedFor(urlEqualTo(standardPath)));
            server.verify(1, getRequestedFor(urlEqualTo(expressPath)));
            server.verify(1, getRequestedFor(urlEqualTo(repeatedService)));
            assertEquals(3, server.getAllServeEvents().size());
            assertEquals(List.of(repeatedService),
                    server.findAllUnmatchedRequests().stream().map(request -> request.getUrl()).toList());

            System.out.printf("STANDARD quote: %s%n", standard.body().strip());
            System.out.printf("EXPRESS quote: %s%n", express.body().strip());
            System.out.printf("Repeated service query: HTTP %d. Journal entries: %d.%n",
                    unmatched.statusCode(), server.getAllServeEvents().size());
        } finally {
            server.stop();
        }
    }

    private static HttpResponse<String> getQuote(HttpClient client, WireMockServer server, String path)
            throws IOException, InterruptedException {
        var uri = URI.create("http://127.0.0.1:" + server.port() + path);
        var request = HttpRequest.newBuilder(uri).timeout(Duration.ofSeconds(3)).GET().build();
        return client.send(request, HttpResponse.BodyHandlers.ofString());
    }

    private static void assertQuote(HttpResponse<String> response, String expectedJson) {
        assertEquals(200, response.statusCode());
        assertTrue(response.headers().firstValue("Content-Type").orElseThrow().startsWith("application/json"));
        assertTrue(equalToJson(expectedJson).match(response.body()).isExactMatch(), response.body());
    }
}
