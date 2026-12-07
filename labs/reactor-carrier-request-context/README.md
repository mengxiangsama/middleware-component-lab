# Project Reactor：两个承运报价复用线程，请求编号不串

**解决什么问题：**聚合接口同时查东、西仓报价，切换调度线程后入口的 ThreadLocal 可能读不到；反过来复用工作线程也不能把一个调用的编号给下一个。预期两个调用各自携带合成的关联编号，无上下文的新调用不借用旧值。

**怎么使用：**靠近订阅入口为每个调用注册 `contextWrite`，在依赖它的上游操作内用 `deferContextual` 读取。Context 随订阅而不是随线程；`contextWrite` 对它上游的读取生效，别放到读取算子之前。编号只用于诊断，不代替认证权限或向外发送授权信息。

1. 准备 JDK 21、curl；运行 `sh labs/reactor-carrier-request-context/verify.sh`，脚本下载临时 Reactor 3.9.0 JAR 和 Reactive Streams 1.0.4。
2. [Verify.java](Verify.java) 先切到真实单线程调度器，入口 ThreadLocal 在那里为空。将写 Context 放到读取前也得不到编号。
3. 正确组合两个订阅，核对同一工作线程上东仓读取 `quote-east`、西仓读取 `quote-west`；再发独立订阅仍为未知。接入项目前先决定缺编号的独立日志策略，不复用其他请求的值。

Debian 13 / OpenJDK 21.0.13.1 / Reactor 3.9.0。仅 JVM 内模拟报价元信息，不验证 Spring WebFlux、MDC 桥、真实服务或跨进程传输。

[Reactor Context 参考](https://projectreactor.io/docs/core/release/reference/advancedFeatures/context.html) · [deferContextual 上游实现](https://github.com/reactor/reactor-core/blob/main/reactor-core/src/main/java/reactor/core/publisher/MonoDeferContextual.java)
