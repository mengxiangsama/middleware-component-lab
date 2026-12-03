# Caffeine 按商品快照字节数限制本地缓存

商品列表服务把 SKU 快照缓存在应用进程内。只按条目数设置容量时，短标题和包含大段详情的快照各占一个名额，难以把缓存的商品内容控制在预算内。Caffeine 可以用 `weigher` 定义每条快照的权重，再用 `maximumWeight` 限制保留条目的总权重。

| 组件 | 在项目中的分工 |
| --- | --- |
| 应用的商品快照 | 按 SKU 保存不可变的数据，更新时用新对象替换。 |
| Caffeine 加权缓存 | 对每次写入或替换计算权重，在超过总预算时按缓存策略淘汰条目。 |
| `Policy.Eviction` 和移除监听 | 读取当前权重，区分替换通知和 `SIZE` 容量移除通知。 |

## 接入步骤

1. 引入 `com.github.ben-manes.caffeine:caffeine:3.3.1`。为缓存选择统一的计量单位，本例用快照内容的 UTF-8 编码字节数。权重预算覆盖这部分内容，估算 JVM 堆占用时还要考虑对象、键和缓存元数据。[实验 POM](pom.xml)
2. 用 `maximumWeight` 和 `weigher` 构建缓存。同一个 SKU 的快照有变化时，调用 `cache.put(sku, newSnapshot)` 替换原值。Caffeine 在写入或更新时称重，随后保留该条目的权重。[加权淘汰](https://github.com/ben-manes/caffeine/wiki/Eviction#size-based)
3. 通过 `policy().eviction().weightedSize()` 观察当前总权重。用移除监听的 `RemovalCause.SIZE` 识别容量事件。本地测试在每个阶段先调用 `cleanUp()` 完成维护，并用同步执行器收集通知。[Caffeine Policy](https://github.com/ben-manes/caffeine/wiki/Policy) · [移除监听](https://github.com/ben-manes/caffeine/wiki/Removal)

```java
Cache<String, ProductSnapshot> cache = Caffeine.newBuilder()
        .maximumWeight(8 * 1024L)
        .weigher((String sku, ProductSnapshot snapshot) -> snapshot.utf8Bytes())
        .build();
```

## 运行与验证

准备 JDK 17+ 和可下载 Maven 依赖的网络。在仓库根目录运行。

```sh
./mvnw -B -ntp -f labs/caffeine-weighted-product-cache/pom.xml clean test
```

2026-12-03 在 macOS ARM64、JDK 17.0.16 和 Caffeine 3.3.1 上实测，1 项测试通过。两个 1024 字符快照分别使用 ASCII 和汉字，UTF-8 权重为 1024 和 3072 字节。用新汉字快照替换原 ASCII 快照后，旧对象保持不变，Caffeine 对该 SKU 记录的权重变为 3072 字节。[测试代码](src/test/java/io/github/middlewarelab/caffeineweight/WeightedProductCacheTest.java)

| 操作 | 实测权重与移除原因 |
| --- | --- |
| 写入两份初始快照 | `weightedSize` 为 4096 字节。 |
| 用新快照替换第一份 | `weightedSize` 为 6144 字节，旧对象的移除原因为 `REPLACED`。 |
| 再提交一份 4096 字节快照 | 拟入缓存总权重为 10240，超过 8192 字节预算。一次实测出现 4096 字节的 `SIZE` 移除，维护后保留 6144 字节。 |

测试核对维护后的权重在预算内、与保留快照权重相等，也核对保留与容量移除的权重之和等于拟入缓存的总权重。实际保留哪些 SKU 由 Caffeine 的缓存策略决定。

## 官方资料

- [Caffeine 3.3.1 发布记录](https://github.com/ben-manes/caffeine/releases/tag/v3.3.1) · [Caffeine 加权配置](https://github.com/ben-manes/caffeine/wiki/Eviction#size-based)
