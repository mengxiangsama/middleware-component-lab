# Caffeine：明确无报价可短缓存，报价服务故障不要缓存成无价

## 这个组件在项目中解决什么问题

商城列表从报价服务查公开价。某个 SKU 还未出价，短时间反复查询会压上游；但一次 503 若也缓存成「无报价」，即使服务恢复返回有效 ¥0.00，列表仍不显示。目标是三种状态分开：明确未定价、报价暂不可用、已有金额（含 0）。

## 怎么使用

1. 约定明确的权威响应。示例专用报价接口的 404 表示 SKU 尚无本期可公开报价；普通路由 404、权限失败、503、超时或坏数据都不能当作该事实。真实接口若可能返回多种 404，应再校验业务码。只缓存本例的公开口径，不把会员报价混入同一键。
2. 用 `LoadingCache<String, OptionalInt>`。HTTP 200 校验后返回整数分（0 是已定价）；已确认未定价返回 `OptionalInt.empty()`；故障抛出，由页面展示暂不可用或短暂退避，不生成无价缓存项。
3. 配置 Caffeine `Expiry`：示例未定价 30 秒，正常价 60 秒；读取时返回剩余寿命，访问不会无限延长。报价本身有更短有效期时必须遵守它。需要发布后立即生效时，接入[版本隔离与读一致性](../../docs/scenarios/catalog-sku-price-publication.md#price-cache)，不能只依赖此 TTL 示例。业务如果不允许任何旧无价时间，可以不缓存缺价。

## 最小运行与核对

依赖 JDK 21 和 `com.github.ben-manes.caffeine:caffeine:3.3.1`，在仓库根运行：

```sh
work=$(mktemp -d)
trap 'rm -rf -- "$work"' EXIT
curl -fsSL https://repo.maven.apache.org/maven2/com/github/ben-manes/caffeine/caffeine/3.3.1/caffeine-3.3.1.jar -o "$work/caffeine.jar"
java --class-path "$work/caffeine.jar" labs/caffeine-public-price-negative-cache/Verify.java
```

[可运行 Java](Verify.java)启动自己的真实回环 HTTP 服务，使用 JDK HttpClient 读取，再用可控时钟推进 Caffeine TTL。Debian 13.7 x86_64 / JDK 21.0.13.1 / Caffeine 3.3.1，两次实测：

- 错误对照：503 缓存成缺价，恢复有效 0 分仍不回源。
- 正确分流：503 没写缓存；下一次实际 HTTP 返回 0 分，作为正常报价。
- 确认的 404 在 30 秒内抑制重复读取，临到期访问不续期；到期回源显示 ¥17.49，随后按报价寿命使用。

只验单 JVM、回环 HTTP 与独立时钟；没有验证并发改价、网关 404 来源识别、集群、生产告警或成员价格。

参考：[Caffeine 加载](https://github.com/ben-manes/caffeine/wiki/Population) · [过期与可控时钟](https://github.com/ben-manes/caffeine/wiki/Eviction) · [3.3.1 Expiry 源码](https://github.com/ben-manes/caffeine/blob/v3.3.1/caffeine/src/main/java/com/github/benmanes/caffeine/cache/Expiry.java)。
