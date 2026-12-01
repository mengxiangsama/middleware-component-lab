package io.github.middlewarelab.apiversion;

import java.net.URI;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.time.Duration;

import org.junit.jupiter.api.Test;
import org.junit.jupiter.params.ParameterizedTest;
import org.junit.jupiter.params.provider.ValueSource;
import org.skyscreamer.jsonassert.JSONAssert;
import org.skyscreamer.jsonassert.JSONCompareMode;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.boot.test.web.server.LocalServerPort;

import static org.junit.jupiter.api.Assertions.assertEquals;

@SpringBootTest(webEnvironment = SpringBootTest.WebEnvironment.RANDOM_PORT,
        properties = "server.address=127.0.0.1")
class OrderApiVersionTest {
    private static final String VERSION_1 = """
            {"id":101,"status":"PAID"}
            """;
    private static final String VERSION_2 = """
            {"id":101,"state":{"code":"PAID","label":"Paid"}}
            """;

    @LocalServerPort
    private int port;

    private final HttpClient client = HttpClient.newBuilder()
            .connectTimeout(Duration.ofSeconds(5))
            .build();

    @Test
    void preservesTheOriginalContractWhenTheHeaderIsAbsent() throws Exception {
        assertOrder(get(null), VERSION_1);
    }

    @Test
    void routesTheSamePathToTheRequestedContract() throws Exception {
        assertOrder(get("1.0"), VERSION_1);
        assertOrder(get("2.0"), VERSION_2);
    }

    @ParameterizedTest
    @ValueSource(strings = {"3.0", "malformed"})
    void rejectsInvalidVersions(String version) throws Exception {
        assertEquals(400, get(version).statusCode());
    }

    private HttpResponse<String> get(String version) throws Exception {
        HttpRequest.Builder request = HttpRequest.newBuilder(
                URI.create("http://127.0.0.1:" + port + "/orders/101"))
                .timeout(Duration.ofSeconds(5))
                .header("Accept", "application/json")
                .GET();
        if (version != null) {
            request.header("API-Version", version);
        }
        return client.send(request.build(), HttpResponse.BodyHandlers.ofString());
    }

    private void assertOrder(HttpResponse<String> response, String expectedBody) throws Exception {
        assertEquals(200, response.statusCode());
        assertEquals("API-Version", response.headers().firstValue("Vary").orElseThrow());
        JSONAssert.assertEquals(expectedBody, response.body(), JSONCompareMode.STRICT);
    }
}
