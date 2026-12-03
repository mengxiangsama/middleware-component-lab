package io.github.middlewarelab.mcpstock;

import io.modelcontextprotocol.modern.McpSchema.CallToolResult;
import io.modelcontextprotocol.modern.McpSchema.Implementation;
import io.modelcontextprotocol.modern.McpSchema.TextContent;
import io.modelcontextprotocol.modern.McpSchema.Tool;
import io.modelcontextprotocol.modern.client.McpClient;
import io.modelcontextprotocol.modern.client.McpSyncClient;
import io.modelcontextprotocol.modern.client.transport.HttpClientMcpTransport;
import io.modelcontextprotocol.modern.server.McpServer;
import io.modelcontextprotocol.modern.server.feature.ToolsFeature;
import io.modelcontextprotocol.modern.server.transport.HttpServletMcpTransport;
import org.apache.catalina.startup.Tomcat;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;

import java.nio.file.Path;
import java.time.Duration;
import java.util.List;
import java.util.Map;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertInstanceOf;
import static org.junit.jupiter.api.Assertions.assertNotNull;
import static org.junit.jupiter.api.Assertions.assertTrue;

class WarehouseStockMcpTest {
    @TempDir
    Path tomcatDirectory;

    @Test
    void discoversAndCallsTheReadOnlyToolOverStatelessHttp() throws Exception {
        var tools = new WarehouseStockTools(Map.of("BIKE-42", 17, "EMPTY-18", 0));
        var server = McpServer.builder()
                .serverInfo(Implementation.builder("warehouse-stock", "1.0.0").build())
                .feature(ToolsFeature.ofSync(tools))
                .build();
        var servlet = HttpServletMcpTransport.builder(server).endpoint("/mcp").build();

        var tomcat = new Tomcat();
        tomcat.setBaseDir(tomcatDirectory.toString());
        tomcat.setPort(0);
        var connector = tomcat.getConnector();
        connector.setProperty("address", "127.0.0.1");
        var context = tomcat.addContext("", tomcatDirectory.toString());
        Tomcat.addServlet(context, "mcp", servlet).setAsyncSupported(true);
        context.addServletMappingDecoded("/mcp", "mcp");

        try {
            tomcat.start();
            var transport = HttpClientMcpTransport.builder("http://127.0.0.1:" + connector.getLocalPort() + "/mcp")
                    .build();
            var client = client(transport, "warehouse-console");
            var discovery = client.discover();
            assertEquals(List.of("2026-07-28"), discovery.supportedVersions());
            assertNotNull(discovery.capabilities().tools());

            var catalog = client.listTools().list().tools();
            assertEquals(List.of(WarehouseStockTools.LOOKUP), catalog.stream().map(Tool::name).toList());
            var tool = catalog.get(0);
            assertEquals(Boolean.TRUE, tool.annotations().readOnlyHint());
            assertEquals(List.of("sku"), tool.inputSchema().get("required"));

            assertStock(client.tool(tool).arguments(Map.of("sku", "BIKE-42")).call(), "BIKE-42", 17);

            var freshClient = client(transport, "shipping-console");
            assertStock(freshClient.tool(tool).arguments(Map.of("sku", "EMPTY-18")).call(), "EMPTY-18", 0);

            var unknown = client.tool(tool).arguments(Map.of("sku", "MISSING-99")).call();
            assertEquals("Unknown SKU: MISSING-99", errorText(unknown));

            var badArgument = client.tool(tool).arguments(Map.of("sku", 42)).call();
            assertTrue(errorText(badArgument).startsWith("Invalid arguments:"));

            System.out.println("MCP 2026-07-28: discovered get_warehouse_stock; BIKE-42=17, EMPTY-18=0");
            System.out.println("Unknown SKU and non-string sku both returned isError=true");
        } finally {
            server.closeGracefully();
            try {
                tomcat.stop();
            } finally {
                tomcat.destroy();
            }
        }
    }

    private static McpSyncClient client(HttpClientMcpTransport transport, String name) {
        return McpClient.sync(transport)
                .clientInfo(Implementation.builder(name, "1.0.0").build())
                .roundTimeout(Duration.ofSeconds(5))
                .build();
    }

    private static void assertStock(CallToolResult result, String sku, int available) {
        assertFalse(Boolean.TRUE.equals(result.isError()));
        assertEquals(Map.of("sku", sku, "available", available), result.structuredContent());
    }

    private static String errorText(CallToolResult result) {
        assertEquals(Boolean.TRUE, result.isError());
        assertEquals(1, result.content().size());
        return assertInstanceOf(TextContent.class, result.content().get(0)).text();
    }
}
