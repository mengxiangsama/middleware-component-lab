# Caffeine AsyncCache：一个报价调用超时，不影响同 SKU 的其他调用

## 解决什么问题，怎么使用

同一个 SKU 的两个读请求共享一次报价回源。先到的请求只愿意等很短时间，另一个请求还能继续等。如果把 `orTimeout` 直接加在缓存返回的同一个 `CompletableFuture` 上，它会把共享加载本身置成失败，另一个调用也拿不到随后返回的报价。正确做法是先为每个调用创建独立的等待视图。

需要 JDK 21、curl 和 Maven Central，脚本下载 Caffeine 3.3.1 到临时目录并自动清理：

```sh
sh labs/caffeine-async-caller-timeout/verify.sh
```

## 接入步骤

1. 用 `AsyncCache.get(key, loader)` 让同键的读请求共享加载。缓存键必须覆盖实际决定报价的业务范围；不要让不同会员或不同市场的报价意外共享。
2. 对调用方返回 `cache.get(key, loader).copy().orTimeout(...)`，不要原地改变或取消共享 Future。假如想在超时后返回自己的默认响应，也在这份独立视图上处理。
3. 另给实际对外请求一个合适的总超时。某个调用者不等了不代表回源任务被关掉；持续挂住的工作仍要有资源上限，不能只给视图做超时。

## 如何核对

脚本用真实 Caffeine 缓存与受控的异步报价夹具（无网络）。两个并发等待者拿到同一共享 Future：错误写法让两者都因第一次超时失败；正确写法只有短预算调用失败，随后源站夹具返回 219，第二个调用和后续缓存读取都拿到 219，并确认只执行一次加载。没有验证生产 HTTP、熔断器或缓存集群。

[Caffeine 3.3.1 AsyncCache](https://github.com/ben-manes/caffeine/blob/v3.3.1/caffeine/src/main/java/com/github/benmanes/caffeine/cache/AsyncCache.java) · [JDK CompletableFuture](https://docs.oracle.com/en/java/javase/21/docs/api/java.base/java/util/concurrent/CompletableFuture.html)
