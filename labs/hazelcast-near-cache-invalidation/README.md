# Hazelcast IMap + Java Near Cache：库存展示的本地命中与跨连接失效

## 项目中解决什么问题

商品详情页频繁读取同一个仓库 SKU 的库存。每次都访问远程 `IMap` 会增加网络往返。Java 客户端的 Near Cache 可以在本地保留近期读取的库存副本。仓库更新同一个 SKU 后，Hazelcast 发出失效事件，客户端移除旧副本，下一次读取再从 `IMap` 取新值。这适合允许短暂延迟的库存展示。下单扣减仍应由库存系统按原子规则执行。

## 怎么一起用

1. 引入 Maven 依赖 `com.hazelcast:hazelcast:5.7.0`。示例由一个 Hazelcast Member 提供 `warehouse-stock` 这张 `IMap`，门店客户端通过 TCP 连接它。
2. 在读端的 `ClientConfig` 上加同名 Near Cache 配置并开启变更失效。读端调用 `getMap("warehouse-stock").get("east/sku-42")` 按键读取。

   ```java
   clientConfig.addNearCacheConfig(
           new NearCacheConfig("warehouse-stock").setInvalidateOnChange(true));
   ```

3. 库存写端更新同一张 `IMap` 的相同键，例如将 `east/sku-42` 从 7 改为 3。读端可从 `getLocalMapStats().getNearCacheStats()` 查看本地命中、未命中和失效计数。

跨连接失效是异步的。在客户端处理事件前，展示可能短暂读到旧值。测试关闭 Member 的失效批量发送，并将客户端 TTL 和空闲过期设为 0，用失效计数和条目数确认旧副本由写入触发失效。生产环境的默认批量发送和配置项见 [Hazelcast Near Cache 文档](https://docs.hazelcast.com/hazelcast/5.7/cluster-performance/near-cache) 和 [Member 系统属性](https://docs.hazelcast.com/hazelcast/5.7/system-properties)。

## 运行与验证

需要 JDK 17，从仓库根目录执行。JUnit 在同一 JVM 里创建独立的 Member 和 Client，通过本机动态 TCP 端口连接，测试结束后关闭两端。

```bash
./mvnw -B -ntp -f labs/hazelcast-near-cache-invalidation/pom.xml clean test
```

在 macOS ARM64、JDK 17.0.16、Hazelcast 5.7.0 实测通过。

| 操作 | 客户端结果 |
| --- | --- |
| 前两次读取 | 都返回 7，第一次未命中，第二次命中 |
| Member 写入 3 | 五秒内观测到客户端缓存条目从 1 变为 0，失效计数实测增加 1 |
| 再读两次 | 都返回 3，第一次未命中，第二次命中，累计命中和未命中各 2 次 |

版本和统计 API 参见 [Hazelcast 5.7.0 发布说明](https://github.com/hazelcast/hazelcast/releases/tag/v5.7.0) 和 [NearCacheStats](https://docs.hazelcast.org/docs/5.7.0/javadoc/com/hazelcast/nearcache/NearCacheStats.html)。
