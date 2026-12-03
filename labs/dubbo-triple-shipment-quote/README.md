# Apache Dubbo Triple + Java 查询仓库运费

订单服务结算时需要从运费服务取得报价。同一件数在东仓和西仓可以按不同规则计费。本例用 Java 接口约定报价请求和响应，Dubbo Triple 负责把订单端的调用发到运费端，响应包含仓库、箱数和以分计的运费。

## 怎样接入

1. 引入 `org.apache.dubbo:dubbo:3.3.7`。Provider 和 Consumer 共享 [ShipmentQuoteService](src/main/java/io/github/middlewarelab/dubbo/ShipmentQuoteService.java) 接口及 [报价 DTO](src/main/java/io/github/middlewarelab/dubbo/ShipmentQuote.java)。
2. Provider 实现报价规则，通过 `ServiceConfig` 注册接口和实现。配置 `ProtocolConfig("tri", -1)`，本实验让 Dubbo 选择可用端口，并绑定到 IPv6 回环地址 `::1`。
3. Consumer 通过 `ReferenceConfig` 指定同一个接口和 `tri://[::1]:<port>/<接口全名>`。两端都用 `RegistryConfig.NO_AVAILABLE`，由直连地址决定访问目标。实验显式设置 `setInjvm(false)`，经过实际网络连接后调用 `quote(warehouse, cartons)`。

## 运行验证

在仓库根目录用 JDK 17 运行。测试在本机启动 Provider 和 Consumer 两个 Dubbo 应用，Provider 运行于子 JVM，需要系统启用 IPv6 回环。首次运行需要下载 Maven 依赖。

```bash
./mvnw -B -ntp -f labs/dubbo-triple-shipment-quote/pom.xml clean test
```

| 请求 | 实测响应 |
| --- | --- |
| 东仓 `EAST`，3 箱 | `ShipmentQuote[warehouse=EAST, cartons=3, feeFen=1100]` |
| 西仓 `WEST`，3 箱 | `ShipmentQuote[warehouse=WEST, cartons=3, feeFen=1800]` |

Provider 的 RPC 上下文记录了两次带客户端端口的回环调用。测试先关闭 Consumer，再通知 Provider 退出，随后核对 Provider 的监听端口已关闭。

## 官方资料

- [Apache Dubbo 3.3.7](https://github.com/apache/dubbo/releases/tag/3.3.7) · [用 Java 接口开发 Triple 服务](https://dubbo.apache.org/en/overview/mannual/java-sdk/tasks/protocols/triple/interface/)
- [Provider 直连](https://dubbo.apache.org/en/overview/mannual/java-sdk/tasks/framework/more/explicit-target/) · [Provider 地址配置](https://dubbo.apache.org/en/overview/mannual/java-sdk/tasks/framework/more/set-host/)
