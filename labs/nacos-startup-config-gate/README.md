# Nacos + Spring Boot：服务启动前核对关键配置来源

**解决什么？** 订单服务能打印 Nacos 地址，不代表读到了订单配置。Data ID 写错时可能回落到本地默认；就算远端版本对，启动参数还可能把数据源盖回本地。两种情况都不应把订单流量放进来。

**怎么用？** 应用启动时先从确切的 namespace、Group、Data ID 读取必需版本，再用实际属性绑定结果校验关键值与来源。允许覆盖时明确列出来源和准许目标；不满足就退出，或保持未就绪直到修复。不要只看 discovery、远端版本标记或「值不为空」。

1. 发布 `public / ORDERS / orders.properties`，样例为 `gate.revision=12`、`gate.datasource=orders-primary`、`gate.redis=orders-cache`。三项是合成的版本和依赖别名，不是真实连接串。
2. [Gate.java](Gate.java) 用 Nacos Client HTTP API 拉取配置，再把远端和合成本地来源加入 Spring Environment；用 Spring Boot Binder 取实际值，校验远端版本和必需远端字段、有效值与允许来源，成功才刷新 Spring 应用上下文。生产框架接入时应从实际加载后的 Environment 查源与绑定值；若有多种有效数据源，映射锚定于可信发布清单或经过核准的环境覆盖。记录理由和来源名，不把连接串、密码或整份配置写进日志。
3. 验证失败时报告缺远端/意外覆盖等原因，保持不接流量。若依赖只偶发抖动，不要把所有外部依赖故障都设成 liveness；可按业务设计启动门禁或 readiness。配置中心异常时是否允许恢复最后已验证版本要单独设计。

## 运行与核对

```sh
sh labs/nacos-startup-config-gate/verify.sh
```

Linux x86_64、JDK 21、Python 3、tar、curl、OpenSSL、sha256sum。使用校验过的官方 Nacos 3.3.1 发布包，回环 HTTP/gRPC，独立进程，不需 Docker。客户端演示使用同一发行包内的 Spring Boot **4.0.9** Binder、Spring Framework **7.0.10** 环境和上下文；直接调用 Nacos HTTP API，**不是 Spring Cloud Alibaba 自动加载测试**。实际使用 SCA 时先核对 Boot/SCA 版本，再决定 bootstrap 或 Config Data import，不照搬本例的装载方式。

| 托管 Linux x86_64、JDK 21.0.13.1，2026-12-16 | 业务进程结果 |
| --- | --- |
| 正确 Data ID，关键配置来自远端 | READY，退出 0 |
| 误用 Data ID，本地仍有默认数据源 | BLOCKED，退出 2 |
| 远端版本正确但本地覆盖数据源 | BLOCKED，退出 2 |
| 明确允许的来源替换成已核准备用目标 | READY，退出 0 |
| 允许覆盖但目标不在允许范围 | BLOCKED，退出 2 |
| 值等于远端但实际来自未批准覆盖 | BLOCKED，退出 2 |

[启动与实测断言](verify.sh) · [官方 Nacos 3.3.1](https://github.com/alibaba/nacos/releases/tag/3.3.1) · [Nacos 配置客户端 API](https://nacos.io/en/docs/latest/manual/user/open-api/) · [Spring Boot 外部配置](https://docs.spring.io/spring-boot/reference/features/external-config.html) · [Binder API](https://docs.spring.io/spring-boot/api/java/org/springframework/boot/context/properties/bind/Binder.html)。未连接真实数据库、Redis、MSE，不验证 SCA 的 bootstrap/import、服务注册、Kubernetes 探针、认证或热更新。

<a id="orders-readiness"></a>

## 端口已开与接单就绪分开

[接入场景](../../docs/scenarios/nacos-startup-config-gate.md#orders-readiness)。2026-12-17 OpenAI 托管 Debian 13 x86_64，JDK 21.0.13.1；来自校验后的 Nacos 3.3.1 发行包的 Spring Boot 4.0.9 与 Spring Framework 7.0.10。执行 `sh labs/nacos-startup-config-gate/verify.sh --readiness`；不依赖 Docker。JDK HTTP 监听在 127.0.0.1，脚本先短暂阻塞初始化以观测探针，随后真实读 Nacos、校验绑定并尝试刷新 Spring context。

| 条件 | livez | readyz | orders |
| --- | --- | --- | --- |
| HTTP 已监听，配置门禁未运行 | 200 | 503 | 503 |
| Data ID 不存在、或本地同值但来源不符 | 200 | 503 | 503 |
| 远端正确且初始化完成、或备用地址的覆盖获准 | 200 | 200 | 200 |

测试里的触发文件用于稳定观测时序，不是部署参数。远端配置未授权或不可验证时，不能把返回 200 的存活探针当可接单证据。当前只是 Java 回环订单端点，未启动本例订单依赖、真实集群、SCA 或 Actuator。旧的 `verify.sh` 仍保留立即退出式对照。
