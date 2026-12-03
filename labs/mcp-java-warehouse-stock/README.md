# MCP Java SDK + Tomcat 查询仓库库存

## 项目中解决什么问题

客服工作台、内部助手或其他工具客户端希望查询一件货品还有多少库存。用 MCP 可以把现有的库存查询包装成一个带参数和结果定义的工具。客户端先发现工具，再提交 SKU，库存查询的业务逻辑仍由仓库服务负责。示例用固定库存演示真实的客户端与服务端通信。

## 怎么一起用

1. 使用 JDK 17 和 Maven 依赖 `io.modelcontextprotocol.sdk:mcp:2.2.0`，在两端使用 `io.modelcontextprotocol.modern` 包。这里用的协议版本是 `2026-07-28`，请求各自携带协议元数据，客户端可以直接发现服务和工具。
2. 在服务端实现 `McpSyncToolRepository`，用 `ToolsFeature.ofSync(...)` 注册 `get_warehouse_stock`。输入 JSON Schema 要求非空字符串 `sku`，成功结果按输出 Schema 返回 `sku` 和整数 `available`。工具只读库存映射，并标记 `readOnlyHint=true`。 [工具代码](src/main/java/io/github/middlewarelab/mcpstock/WarehouseStockTools.java)
3. 用 `HttpServletMcpTransport` 将 SDK 服务挂到 Tomcat 的 `/mcp`，为该 Servlet 启用异步支持。Java 客户端用 `HttpClientMcpTransport` 连接，依次调用 `discover()`、`listTools().list()`，再把拿到的工具定义传给 `client.tool(tool).arguments(Map.of("sku", "BIKE-42")).call()`。示例只在回环地址开放服务，用内存数据完成查询。 [客户端和 Servlet 接入](src/test/java/io/github/middlewarelab/mcpstock/WarehouseStockMcpTest.java)

## 运行与验证

在仓库根目录使用 JDK 17 执行。测试启动嵌入式 Tomcat，分配回环随机端口，运行 SDK 客户端后停止容器。

```bash
./mvnw -B -ntp -f labs/mcp-java-warehouse-stock/pom.xml clean test
```

在 macOS ARM64、OpenJDK 17.0.16、MCP Java SDK 2.2.0 和 Tomcat 11.0.29 实测。

| 客户端操作 | 实测结果 |
| --- | --- |
| 发现服务与工具 | 支持 `2026-07-28`，发现唯一工具 `get_warehouse_stock`，必填参数为 `sku` |
| 查询 `BIKE-42` | 返回结构化库存 `{"sku":"BIKE-42","available":17}` |
| 新客户端直接用已发现的工具定义查询 `EMPTY-18` | 成功返回库存 0 |
| 查询未登记的 `MISSING-99`，或用数字作为 SKU | 返回工具错误 `isError=true`，分别提示未知 SKU 与参数校验失败 |

MCP Java SDK 2.2.0 同时提供面向旧版协议和 `2026-07-28` 的接口。本例固定使用该版 SDK 的现代客户端和服务端。 [MCP Java SDK 2.2.0 发布说明](https://github.com/modelcontextprotocol/java-sdk/releases/tag/v2.2.0) · [现代客户端](https://java.sdk.modelcontextprotocol.io/2.2.0/client-modern/) · [现代服务端](https://java.sdk.modelcontextprotocol.io/2.2.0/server-modern/) · [Tomcat 11 Servlet 文档](https://tomcat.apache.org/tomcat-11.0-doc/)
