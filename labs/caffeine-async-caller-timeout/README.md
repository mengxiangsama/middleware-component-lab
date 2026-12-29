# Caffeine AsyncCache：一个报价调用超时，不影响同 SKU 的其他调用

## 解决什么问题，怎么使用

同一个 SKU 的两个读请求共享一次报价回源。先到的请求只愿意等很短时间，另一个请求还能继续等。如果把 `orTimeout` 直接加在缓存返回的同一个 `CompletableFuture` 上，它会把共享加载本身置成失败，另一个调用也拿不到随后返回的报价。正确做法是先为每个调用创建独立的等待视图。

需要 JDK 21、curl 和 Maven Central，脚本下载 Caffeine 3.3.1 到临时目录并自动清理：

```sh
sh labs/caffeine-async-caller-timeout/verify.sh
```

共享加载本身收到 503 时，见[HTTP 失败清理和同版重试](#http-retry)。

## 接入步骤

1. 用 `AsyncCache.get(key, loader)` 让同键的读请求共享加载。缓存键必须覆盖实际决定报价的业务范围；不要让不同会员或不同市场的报价意外共享。
2. 对调用方返回 `cache.get(key, loader).copy().orTimeout(...)`，不要原地改变或取消共享 Future。假如想在超时后返回自己的默认响应，也在这份独立视图上处理。
3. 另给实际对外请求一个合适的总超时。某个调用者不等了不代表回源任务被关掉；持续挂住的工作仍要有资源上限，不能只给视图做超时。

## 如何核对

脚本第一部分用真实 Caffeine 缓存与受控的异步报价夹具（无网络）。两个并发等待者拿到同一共享 Future：错误写法让两者都因第一次超时失败；正确写法只有短预算调用失败，随后源站夹具返回 219，第二个调用和后续缓存读取都拿到 219，并确认只执行一次加载。没有验证生产 HTTP、熔断器或缓存集群。

[Caffeine 3.3.1 AsyncCache](https://github.com/ben-manes/caffeine/blob/v3.3.1/caffeine/src/main/java/com/github/benmanes/caffeine/cache/AsyncCache.java) · [JDK CompletableFuture](https://docs.oracle.com/en/java/javase/21/docs/api/java.base/java/util/concurrent/CompletableFuture.html)

<a id="http-retry"></a>
## 商品列表有人超时、源站又返回 503，哪些请求需要重试？

若同一进程要合并公开报价请求并短时复用成功结果，在列表服务复用一个 [HttpQuote](HttpQuote.java)。示例只处理固定市场、币种、公开同价、可信路径段和不可变报价版本。缓存键包含 SKU 与版本，更新先取得权威新版本，再按新键查询。会员价还要隔离授权档位，不能直接套用此键。

1. Caffeine 共享 [HttpClient](https://docs.oracle.com/en/java/javase/21/docs/api/java.net.http/java/net/http/HttpClient.html) 的异步读取。源请求设置 5 秒超时，等待者只限制自己的副本。单个等待超时就向该调用方显示暂不可报价，不清缓存、不另发并行请求。
2. 在共享加载里先检查 HTTP 状态，再把十进制非负整数解析为分。即使 503 响应体是 0，也要让加载异常完成。[失败加载自动移除](https://github.com/ben-manes/caffeine/blob/v3.3.1/caffeine/src/main/java/com/github/benmanes/caffeine/cache/AsyncCache.java)，不能把错误变成免费或回退上版。
3. 有剩余请求预算时，按同一版本有限退避重试。测试轮询仅用于观察失败项已移除，生产无需照搬。读取无写入补偿，重复成功读取最多缓存一分钟，结算另核实价格。

2026-12-29，macOS 26.5 arm64、Corretto 21.0.5、Caffeine 3.3.1。运行 `sh labs/caffeine-async-caller-timeout/verify.sh`，第二部分启动随机回环端口的 HTTP 报价服务。第一版两名调用者共享一次请求，短等待者超时后才放行响应。第二版首次返回 503，下一次请求成功。脚本和另三次独立运行都得到：

```text
v1: timeout, 219, cached=219 HTTP=1
v2: HTTP 503 evicted, retry=259 cached=259 v1=219 totalHTTP=3
```

注入 503 会产生预期异常警告，核对末行和退出码 0。实测仅限本机 Java HTTP 与缓存，未接实际报价源、跨实例缓存、代理或自动重试调度。[上游测试](https://github.com/ben-manes/caffeine/blob/v3.3.1/caffeine/src/test/java/com/github/benmanes/caffeine/cache/AsyncCacheTest.java) · [返回列表报价](../../docs/scenarios/box-list-price-view.md#java-quote)
