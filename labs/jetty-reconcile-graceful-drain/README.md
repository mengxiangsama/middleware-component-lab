# Eclipse Jetty：滚动发布时完成已接收的对账，拒绝新工作

## 解决什么问题，怎么使用

仓库对账服务滚动发布时，一笔请求已经开始写结果，另一笔刚到旧实例。若直接停服务，第一笔可能收不到完成响应；若继续接新单，旧实例一直停不了。用 Jetty `GracefulHandler` 包住请求处理器：进入排空后不再接新业务请求，等待已接收请求完成，再停连接器。

需要 JDK 21、curl 和 Maven Central 网络，在仓库根目录运行：

```sh
sh labs/jetty-reconcile-graceful-drain/verify.sh
```

脚本独立下载 Jetty 12.1.15 所需 JAR，使用真实本机回环 HTTP。退出清理临时依赖，不需 Docker。

## 在哪里接入

1. 引入 `org.eclipse.jetty:jetty-server:12.1.15`。嵌入式 Jetty 用 `server.setHandler(new GracefulHandler(yourHandler))` 保护业务处理树，并设置正值的 `server.setStopTimeout(...)` 作为停机等待预算。独立 Jetty 可查 `graceful` 模块。等待时间需低于平台的整个终止预算，给撤流和关闭连接留时间。
2. 发布流程应先撤掉入口路由或 readiness，再让旧实例排空。此实验为了核对拒绝逻辑，显式调用 `drain.shutdown()`（连接器还在监听）；排空期间直连的请求由 `GracefulHandler` 返回 503，不会进业务代码。直接停连接器后客户端也可能收到连接失败，本例不承诺每种停机方式都看到 503。
3. 工作已完成才完成旧请求的响应回调；排空 future 在旧响应结束后完成。服务应在自己的关停预算内完成等待，然后停止服务器。HTTP 回调不代表数据库提交，此例用受控计数表示一个业务动作；实际要再用落库记录和稳定业务 ID 核对超时后的重试。

## 如何核对

| 操作 | 预期 |
| --- | --- |
| 旧请求先进入处理器，暂不结束回调 | 排空已开始，但 future 仍未完成 |
| 排空时发送新请求 | HTTP 503，业务处理器次数仍为 1，完成计数 0 |
| 释放旧请求 | 原请求 HTTP 200、完成计数恰好 1，随后排空 future 完成 |

只验证真实 Jetty 单机 HTTP 请求生命周期。未运行集群负载均衡、数据库、耗尽停机预算或高并发，也不测试客户端自动退避。

[Jetty GracefulHandler 官方说明](https://jetty.org/docs/jetty/12.1/programming-guide/server/http.html#handler-use-gracefulhandler) · [Jetty graceful 模块](https://jetty.org/docs/jetty/12.1/operations-guide/modules/standard.html#graceful) · [12.1.15 源码](https://github.com/jetty/jetty.project/blob/jetty-12.1.15/jetty-core/jetty-server/src/main/java/org/eclipse/jetty/server/handler/GracefulHandler.java)
