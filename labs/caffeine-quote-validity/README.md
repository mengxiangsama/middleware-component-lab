# Caffeine：报价更新后按新业务截止时间过期

**解决什么问题：**商品报价有各自的有效时刻。商品 000021 在第 3 秒换了一个仅到第 5 秒的新报价，旧值却曾允许缓存到第 10 秒。如果更新回调沿用旧缓存剩余时间，缓存会继续返回已经过期的新报价。

**怎么使用：**给缓存设置自定义 `Expiry`。创建和更新都取新报价的剩余有效期，已过期返回零；普通读取保留 `currentDuration`，不因为读得多而延长。接收上游的墙钟截止时间时，先用可信时钟换算剩余时长，再放到与缓存 ticker 一致的单调时间轴；不要直接拿 Unix 时间减 ticker。

1. 准备 JDK 21、curl、sha256sum。仓库根运行 `sh labs/caffeine-quote-validity/verify.sh`。脚本核对 Caffeine 3.2.3 的临时 JAR 摘要，以源码模式直接跑 [Verify.java](Verify.java)。
2. 第 4 秒仍能读到新报价 1290 分；第 5 秒，反例继续返回 1290，而正确缓存未命中。另一商品在第 5 秒仍有效，到自己的第 12 秒才缺失；收到已经过期的报价也不能读到。
3. 调用方在缓存未命中时走受预算限制的回源或按业务返回“报价失效”。不要让简单的访问续期代替上游报价生效规则，也不要把这个读校验当作下单锁价。

Debian 13 / OpenJDK 21.0.13.1 / Caffeine 3.2.3。使用真实库和可控 ticker，无等待抖动；不测试系统时钟跳变、多 JVM 失效广播、上游和真实报价。

[Caffeine 按时间淘汰](https://github.com/ben-manes/caffeine/wiki/Eviction#time-based) · [v3.2.3 Expiry](https://github.com/ben-manes/caffeine/blob/v3.2.3/caffeine/src/main/java/com/github/benmanes/caffeine/cache/Expiry.java)
