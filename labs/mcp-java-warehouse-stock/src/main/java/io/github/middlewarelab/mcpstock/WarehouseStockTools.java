package io.github.middlewarelab.mcpstock;

import io.modelcontextprotocol.modern.McpSchema.CallToolResult;
import io.modelcontextprotocol.modern.McpSchema.TextContent;
import io.modelcontextprotocol.modern.McpSchema.Tool;
import io.modelcontextprotocol.modern.McpSchema.ToolAnnotations;
import io.modelcontextprotocol.modern.server.McpRequestContext;
import io.modelcontextprotocol.modern.server.McpSyncResponse;
import io.modelcontextprotocol.modern.server.feature.McpSyncTool;
import io.modelcontextprotocol.modern.server.feature.McpSyncToolRepository;
import io.modelcontextprotocol.modern.server.feature.ToolsPage;
import org.jspecify.annotations.Nullable;

import java.util.List;
import java.util.Map;

final class WarehouseStockTools implements McpSyncToolRepository {
    static final String LOOKUP = "get_warehouse_stock";

    private final Map<String, Integer> units;
    private final McpSyncTool lookup;

    WarehouseStockTools(Map<String, Integer> units) {
        this.units = Map.copyOf(units);
        Tool definition = Tool.builder(LOOKUP, Map.of(
                "type", "object",
                "properties", Map.of("sku", Map.of("type", "string", "minLength", 1, "maxLength", 32)),
                "required", List.of("sku"),
                "additionalProperties", false))
                .description("Read available units for a warehouse SKU")
                .annotations(ToolAnnotations.builder().readOnlyHint(true).build())
                .outputSchema(Map.of(
                        "type", "object",
                        "properties", Map.of("sku", Map.of("type", "string"),
                                "available", Map.of("type", "integer", "minimum", 0)),
                        "required", List.of("sku", "available"),
                        "additionalProperties", false))
                .build();
        lookup = McpSyncTool.of(definition, (context, request) ->
                McpSyncResponse.result(readStock((String) request.arguments().get("sku"))));
    }

    @Override
    public ToolsPage list(McpRequestContext context, @Nullable String cursor) {
        return ToolsPage.of(List.of(lookup.definition()));
    }

    @Override
    public @Nullable McpSyncTool find(McpRequestContext context, String name) {
        return LOOKUP.equals(name) ? lookup : null;
    }

    private CallToolResult readStock(String sku) {
        Integer available = units.get(sku);
        if (available == null) {
            return CallToolResult.builder()
                    .isError(true)
                    .addContent(TextContent.builder("Unknown SKU: " + sku).build())
                    .build();
        }
        return CallToolResult.builder()
                .structuredContent(Map.of("sku", sku, "available", available))
                .build();
    }
}
