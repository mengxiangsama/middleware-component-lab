# Retrofit + OkHttp 流式下载发货 CSV

## 项目中解决什么问题

对账任务从发货服务下载报表，希望收到首批数据就开始写文件或交给 CSV 解析器。Retrofit 可以用声明式接口发起 HTTP 请求，用 `@Streaming` 将成功响应的 `ResponseBody` 交给调用方逐步读取。OkHttp 负责底层 HTTP 连接和响应读写。

## 怎么一起用

1. Maven 引入 `com.squareup.retrofit2:retrofit:3.0.0`，它依赖 OkHttp 4.12.0。用 `Retrofit.Builder.baseUrl(...)` 指定报表服务地址，创建发货下载接口。 [依赖配置](pom.xml)
2. 把下载方法写成带 `@Streaming` 和 `@GET("exports/shipments.csv")` 的 `Call<ResponseBody>`。默认的 `ResponseBody` 转换会先缓冲完整响应体。加注解后，应用可以在响应体到齐前读到已到达的数据。 [声明式接口](src/main/java/io/github/middlewarelab/retrofithttp/ShipmentExportClient.java) · [Retrofit 内置响应转换源码](https://github.com/square/retrofit/blob/3.0.0/retrofit/src/main/java/retrofit2/BuiltInConverters.java)
3. 拿到响应后先核对 HTTP 状态，再用 `try-with-resources` 管理响应体和目标输出流。用 `body.byteStream()` 逐步复制到文件，或传给支持流式读取的处理器。可以在下载完成后校验完整内容再交给下游。

## 运行与验证

在仓库根目录使用 JDK 17 执行。

```bash
./mvnw -B -ntp -f labs/retrofit-shipment-streaming/pom.xml clean test
```

在 macOS ARM64、OpenJDK 17.0.16、Retrofit 3.0.0 和 OkHttp 4.12.0 实测两项通过。回环 HTTP 服务先发送表头和第一行，测试控制何时发出最后一行。

| 调用方式 | 实测结果 |
| --- | --- |
| `@Streaming` | 最后一行待发送时已能读取并写入前 32 字节。放行后生成 47 字节 CSV，JDK 计算的 SHA-256 为 `58878d0ec85ff6d13d05c33652986e17435ab56be12bb0ce17f5f1d6558d6c72` |
| 默认转换 | 服务端保留最后一行期间，调用在 250 毫秒的观察窗口内未返回。放行后取得完整 CSV |

测试使用相同的响应内容，结束后关闭客户端和服务，并清理临时下载文件。 [验证代码](src/test/java/io/github/middlewarelab/retrofithttp/ShipmentExportStreamingTest.java) · [Retrofit 3.0.0 发布说明](https://github.com/square/retrofit/releases/tag/3.0.0)
