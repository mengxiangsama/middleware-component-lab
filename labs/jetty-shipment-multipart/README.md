# Eclipse Jetty + Jakarta Servlet 接收发货清单

## 项目中解决什么问题

仓库后台在一次请求里提交仓区和发货 CSV。Jetty 解析 `multipart/form-data`，应用从文本字段取得仓区，从文件部分读取清单。容器可以在解析阶段拒绝超出上限的附件，再把合规的上传交给后续导入流程。

## 怎么一起用

1. Maven 引入 `org.eclipse.jetty.ee11:jetty-ee11-servlet:12.1.15`，在 `ServletContextHandler` 把 Servlet 注册到 `POST /shipments/manifests`。客户端用 `multipart/form-data` 发送文本字段 `warehouse` 和文件字段 `manifest`。 [Jetty Servlet 接入](https://jetty.org/docs/jetty/12.1/programming-guide/server/http.html#handler-use-servlet-context)
2. 用 `setMultipartConfig(new MultipartConfigElement(location, maxFileSize, maxRequestSize, fileSizeThreshold))` 设置临时目录、单文件上限、整个 multipart 请求上限和落盘阈值。实验设置文件最多 64 字节、总请求最多 1,024 字节，阈值为 0。实际项目按允许的表格大小调整上限，预留表单字段和分隔符开销。 [Jakarta MultipartConfig 参数](https://jakarta.ee/specifications/servlet/6.1/apidocs/jakarta.servlet/jakarta/servlet/annotation/MultipartConfig.html)
3. Servlet 用 `request.getParts()` 触发解析，按字段名取仓区与附件，流式读取附件并计算 SHA-256，结束时清理临时 `Part`。实际导入可在此处把附件流传给 CSV 解析逻辑，再按业务规则保存。 [接收代码](src/main/java/io/github/middlewarelab/jettymultipart/ShipmentManifestServlet.java) · [Commons CSV 导入示例](../commons-csv-shipment-import/README.md)

## 运行与验证

在仓库根目录使用 JDK 17 执行。

```bash
./mvnw -B -ntp -f labs/jetty-shipment-multipart/pom.xml clean test
```

在 macOS ARM64、OpenJDK 17.0.16、Jetty 12.1.15 和 Servlet 6.1 实测。测试从 Java HTTP 客户端向回环随机端口发送三个真实 multipart 请求。

| 上传 | 实测结果 |
| --- | --- |
| `east` 仓区、64 字节 CSV | HTTP 200，接收记录包含正确仓区、字节数和 SHA-256 |
| 65 字节 CSV，仍在总请求上限内 | 当前 Jetty Servlet 返回 HTTP 400，接收记录仍为一条 |
| 新连接上传 `west` 仓区、64 字节 CSV | HTTP 200，内容摘要一致，接收记录共两条 |

服务停止后临时上传目录为空。Servlet API 规定上传超过配置上限会解析失败，HTTP 400 是本例所用 Jetty 版本的实测响应。 [Servlet getParts 文档](https://jakarta.ee/specifications/servlet/6.1/apidocs/jakarta.servlet/jakarta/servlet/http/HttpServletRequest.html#getParts()) · [Jetty 12.1.15 发布说明](https://github.com/jetty/jetty.project/releases/tag/jetty-12.1.15)
