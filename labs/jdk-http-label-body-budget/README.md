# Java HttpClient：收到了 200，面单下载却还没结束

**解决什么问题？** 仓库查询运单面单时，承运商可以很快返回 HTTP 200 和第一个字节，剩余响应体仍未发送。用 `ofInputStream()` 接收时，响应对象有了不等于面单已到齐；在 JDK 21 的本次 HTTP/1.1 实验中，请求的 `timeout` 没有让后续流式读取按同一时限结束。

**怎么使用？** 将业务预算覆盖到实际消费响应体完成。对有可靠体积上限的小面单，可让 `sendAsync(..., BodyHandlers.ofByteArray())` 返回的原始操作在完整读取后完成，并以剩余业务时长调用 `get`，超时或中断取消操作。到齐后还要校验状态、运单和内容，才能交给打印。不要用本例的全量缓冲接收大小未知或不受信任的大文件；生产需要限制字节数、用有界订阅或流式落临时文件，并确保到期关闭和清理。

## 最小接入与数据流

订单发货服务调用承运商接口，载荷是示例文字 `label:000031:000042`（现实可换为带可核对元数据的面单）。源站先返回响应头和第一个字节，然后等待锁存器。代理打印端没等到完整数据就不发起打印；恢复时用全量返回重新生成。

```java
var op = client.sendAsync(request, HttpResponse.BodyHandlers.ofByteArray());
try {
    var response = op.get(remainingMillis, TimeUnit.MILLISECONDS);
    // 校验 HTTP 状态、完整性和运单绑定，使用校验成功的数据。
} catch (TimeoutException | InterruptedException e) {
    op.cancel(true);
    throw e;
}
```

在同一业务调用开始前记录单调时钟时间，把剩余时间传入等待。如果用 `ofInputStream()`，响应 future 可能已经结束：此时不能只取消已结束的 future，应给读取本身建立预算并关闭未用完的流。取消是客户端尝试，不能假定远端已停止处理；涉及创建面单的操作还应按业务幂等策略处理重试。

## 运行与核对

需 JDK 21。没有外部依赖；真实 JDK HttpClient 请求本轮回环 HTTP 源站。

```sh
java --add-modules jdk.httpserver labs/jdk-http-label-body-budget/Verify.java
```

| 验证 | 结果 |
| --- | --- |
| 请求超时设 1200ms，流只发首字节 | 响应头到达，额外等 1450ms 读取仍未完成；释放后拿到完整标签 |
| 给完整响应体设业务截止时间 | 响应头和首字节已发，截止时取消操作，不使用部分内容 |
| HTTP 200、返回其他运单 | 不接受面单 |
| 正确响应到齐 | 接受运单 `000031` 的标签 |

只覆盖 JDK 21、单机 HTTP/1.1 和小载荷，未验证 HTTPS、HTTP/2、代理、远端是否收到取消，也没有调用真实打印机。

官方资料：[JDK 21 BodyHandlers.ofInputStream](https://docs.oracle.com/en/java/javase/21/docs/api/java.net.http/java/net/http/HttpResponse.BodyHandlers.html#ofInputStream())、[HttpClient.sendAsync](https://docs.oracle.com/en/java/javase/21/docs/api/java.net.http/java/net/http/HttpClient.html#sendAsync(java.net.http.HttpRequest,java.net.http.HttpResponse.BodyHandler))、[OpenJDK 21 客户端源码](https://github.com/openjdk/jdk21u/tree/master/src/java.net.http)。
