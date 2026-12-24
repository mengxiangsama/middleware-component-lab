# Caffeine：明确无报价可短缓存，报价服务故障不要缓存成无价

## 这个组件在项目中解决什么问题

商城列表从报价服务查公开价。某个 SKU 还未出价，短时间反复查询会压上游；但一次 503 若也缓存成「无报价」，即使服务恢复返回有效 ¥0.00，列表仍不显示。目标是三种状态分开：明确未定价、报价暂不可用、已有金额（含 0）。

## 怎么使用

1. 约定明确的权威响应。示例专用报价接口的 404 表示 SKU 尚无本期可公开报价；普通路由 404、权限失败、503、超时或坏数据都不能当作该事实。真实接口若可能返回多种 404，应再校验业务码。只缓存本例的公开口径，不把会员报价混入同一键。
2. 用 `LoadingCache<String, OptionalInt>`。HTTP 200 校验后返回整数分（0 是已定价）；已确认未定价返回 `OptionalInt.empty()`；故障抛出，由页面展示暂不可用或短暂退避，不生成无价缓存项。
3. 配置 Caffeine `Expiry`：示例未定价 30 秒，正常价 60 秒；读取时返回剩余寿命，访问不会无限延长。有明确截止时刻的限时价和缺价，改用[加载与交付两次检查](#timed-price)。需要发布后立即生效时，接入[版本隔离与读一致性](../../docs/scenarios/catalog-sku-price-publication.md#price-cache)，不能只依赖此 TTL 示例。业务如果不允许任何旧无价时间，可以不缓存缺价。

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

<a id="timed-price"></a>
## 限时价到期了，缓存也空了，为什么这次请求还拿到促销价？

**解决什么业务问题？** 商品公开价 1290 分只剩一秒。报价服务在截止时才回包。即使让缓存立即过期，本次加载的调用方仍可能拿到 1290 分。另一条路径是列表组装时先命中，等其他字段查完，命中的价格已经失效。要求在服务端交付这一项时拦住两种过期价，保留下次查到真实零元的能力。

**建议怎么使用？** 仅当来源能给出可信的排他截止时刻，且有效期内不会提前撤价时，才用本例直接缓存单个 SKU。加载成功前和组装列表项的最后一步各检查一次。若可能提前撤价，先看[按发布版本读取](../../docs/scenarios/catalog-sku-price-publication.md#price-cache)。没有可靠时钟或截止字段时，暂停展示限时价并向权威源核对。仅需固定寿命的普通价可用上面的 [Verify.java](Verify.java)。

### 接入商品列表

[TimedPrice.java](TimedPrice.java) 覆盖一个店铺、一个币种的公开价。不同店铺、币种或人群须先隔离缓存和回源上下文。把 `Prices` 放在服务层复用，传入复用的 HTTP 客户端、以斜杠结尾的专用报价路径、可信毫秒时钟和单调计时器。同一个计时器同时供缓存和业务代码使用。

```java
var prices = new TimedPrice.Prices(new TimedPrice.Source(
        client, baseUri, System::currentTimeMillis, Ticker.systemTicker()));
// 在构建列表项时调用，捕获 TimedPrice.Unavailable 后显示“报价暂不可用”。
OptionalInt cents = prices.display("sku-42");
```

1. **解码。** 本例约定 HTTP 200 正文为 `sku-42|1290|截止毫秒`，404 必须由权威报价端返回 `sku-42|UNPRICED|截止毫秒`。末字段是 Unix 毫秒整数。只接受请求的 SKU，金额用非负整数分。0 是明确免费，空值只代表确认未定价。网关普通 404、503、负数、错 SKU 或缺截止字段均报暂不可用，不写缺价。
2. **限制寿命。** 发请求前先采单调计时器，再采可信墙钟。收到完整响应后，按[请求期间回拨保护](#price-inflight-rollback)算两份剩余寿命，与公开价 60 秒或缺价 30 秒上限取最小值。以纳秒记录这段预算和采样点，`Lifetime` 在创建、更新时使用剩余量，读取不续期。上游给的是绝对时刻，不能用它减 `System.nanoTime()`。
3. **拒绝晚到。** 截止点本身已过期。加载器在返回前检查，避免第一次加载就交付旧价。`Prices.deliver` 交付时再看墙钟和单调预算，任一到期就拒绝。旧读者只用 `remove(sku, value)` 条件删除原值，避免误删刚装入的新报价。若加载后还要排队或等待其他服务，把交付检查放在等待之后。
4. **恢复。** 失败不写业务状态，不需要扣款补偿。该次停显，下一次读取可重新回源或使用已经装入的新价。重复读不延长期限。示例没有自动重试，上游持续故障时还需按页面预算限流退避。实际结算要[重新核价](../../docs/scenarios/catalog-sku-price-publication.md#checkout-price-read-view)。

### 运行和验收

需要 JDK 21、POSIX shell、`sha256sum` 或 `shasum`。从仓库根执行，任选一条。[脚本](verify.sh)核对 Caffeine 3.3.1 的 SHA-256，先运行固定寿命回归，再运行限时价案例。默认用 curl 从 Maven Central 下载，也可指定现有 JAR。两组测试都只向本机回环随机端口发请求，退出后停止服务、清理临时副本。

```sh
sh labs/caffeine-public-price-negative-cache/verify.sh
# 已有该版本 JAR 时可离线运行
CAFFEINE_JAR="$HOME/.m2/repository/com/github/ben-manes/caffeine/caffeine/3.3.1/caffeine-3.3.1.jar" \
  sh labs/caffeine-public-price-negative-cache/verify.sh
```

**2026-12-22 实测**　macOS 26.5 arm64、Corretto 21.0.5、Caffeine 3.3.1。临时下载和本机已有 JAR 均通过。固定寿命用例仍能从 503 恢复到 0 分。下表的 HTTP 次数只计限时价程序，从对照开始累计。

| 实测步骤 | 预期结果与关键输出 | 累计 HTTP |
| --- | --- | --- |
| 只靠缓存过期，在 HTTP 返回前把时钟推进至截止点 | `first get=1290, next lookup=miss` | 1 |
| 加载器拒绝同样的迟到回包。新报价有效 2 秒，回源用掉 500 毫秒 | 下一次返回 0 分，截止前 1 毫秒仍命中 | 3 |
| 旧线程命中 0 分后暂停。到期时另一请求装入 1749 分，再恢复旧线程 | 旧线程不给价，新价仍在。90 秒的报价只存 60 秒 | 4 |
| 网关 404、503、迟到缺价依次失败。有效缺价 2 秒后查到 990 分 | `valid absence 2s then 990` | 9 |
| 墙钟提前到期，再取有效缺价。回拨后单调预算仍到期 | 停显旧价，缺价缓存最长 30 秒 | 10 |
| 已装入的 3 秒短价期间回拨。后续收到缺截止、错 SKU、负金额 | 短价未延长，三次错误均未缓存，恢复 1590 分 | 15 |

HTTP 与 Caffeine 在同一 JVM 真实运行。用可控时钟推进延迟和回拨，用线程闩锁控制交付顺序。没有改变系统时间。只验证服务端最后一次校验，当次未覆盖回源期间时钟失准、真实网关身份、跨节点同步、浏览器收到或持续显示的时间。若要求全页同一版本，另看[按批次复核](../../docs/scenarios/catalog-sku-price-publication.md#bulk-price-version)。

官方依据见 [LoadingCache.get](https://github.com/ben-manes/caffeine/blob/v3.3.1/caffeine/src/main/java/com/github/benmanes/caffeine/cache/LoadingCache.java)、[过期策略示例](https://github.com/ben-manes/caffeine/wiki/Eviction#time-based)、[3.3.1 过期测试](https://github.com/ben-manes/caffeine/blob/v3.3.1/caffeine/src/test/java/com/github/benmanes/caffeine/cache/ExpirationTest.java)和 [JDK 21 单调计时](https://docs.oracle.com/en/java/javase/21/docs/api/java.base/java/lang/System.html#nanoTime%28%29)。

<a id="price-inflight-rollback"></a>
## HTTP 请求期间时钟回拨，促销价到期后还能显示吗？

不能。若请求开始时墙钟可信，回包时只看当前时间会低估已经过的时间。比如售价 790 分，离截止还有 500 毫秒，HTTP 期间已过 500 毫秒，墙钟却回拨 400 毫秒。原算法误以为还能展示 400 毫秒。仅在入缓存后启动单调计时已经太晚。

在商品服务的 [Source.request](TimedPrice.java) 中，从来源给出的排他截止时刻分别计算：

- 截止减请求前墙钟，再减单调计时器测出的请求耗时。先换成同一单位。
- 截止减收到响应后的墙钟。墙钟前跳时也不能越过截止。

两者任一耗尽就拒绝交付和缓存，明确缺价也遵守此规则。两者都有效才按上方寿命上限缓存，并继续在交付时复核。时钟恢复可信后可重新回源。若请求前就已失准，本算法不能纠偏，需要上游重新确认或暂不展示。参见[场景选型](../../docs/scenarios/catalog-sku-price-publication.md#price-inflight-rollback)。

从仓库根目录执行 `sh labs/caffeine-public-price-negative-cache/verify.sh`。2026-12-25，macOS 26.5 arm64、OpenJDK 25+36、Caffeine 3.3.1。真实回环 HTTP 和缓存，可控时钟注入延迟与回拨，未调整系统时钟。旧实现新增断言报 `accepted late response`。修正后两次通过，原有 503、零元、缺价、并发替换及加载后回拨用例也通过。

```text
PASS in-flight rollback: late 790 and UNPRICED withheld, neither cached
PASS 500ms offer, 300ms elapsed: zero at 499ms, miss at 500ms, reload=1590 calls=19
```

最后一笔零元价还剩 500 毫秒，请求耗时 300 毫秒，期间回拨 250 毫秒。缓存最多再用 200 毫秒。第 499 毫秒仍为零元，第 500 毫秒未命中，校正测试时钟后回源得到 1590 分。仅验单 JVM，未验系统休眠、节点对时或浏览器撤价。

[Caffeine 过期回调](https://raw.githubusercontent.com/ben-manes/caffeine/v3.3.1/caffeine/src/main/java/com/github/benmanes/caffeine/cache/Expiry.java) · [过期测试](https://raw.githubusercontent.com/ben-manes/caffeine/v3.3.1/caffeine/src/test/java/com/github/benmanes/caffeine/cache/ExpirationTest.java) · [JDK 单调计时](https://docs.oracle.com/en/java/javase/25/docs/api/java.base/java/lang/System.html)
