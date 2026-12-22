# Caffeine：报价回源到了慢副本，不让缓存刷新成旧价

**解决什么问题？** 详情页已经显示新版 ¥219，刷新从落后的只读来源拿到旧版 ¥149。HTTP 成功不表示拿到了更新的业务数据。直接用这个结果替换缓存，价格会倒退，旧值还会重新获得一段缓存时间。

**怎么使用？** 有版本号的同一报价范围内，在 Caffeine 的 `CacheLoader.reload(key, old)` 比较返回版与原缓存版。低版或同版内容冲突，让刷新明确失败，旧值只保留到原硬过期。过期后没有比较基准，`load(key)` 读权威端；权威端也不可用时返回报价不可用，不靠旧副本兜底。

1. 引入 `com.github.ben-manes.caffeine:caffeine:3.3.1`，使用 `LoadingCache` 和 `expireAfterWrite`。[最小 loader](Verify.java)把初读和刷新的来源分开；配置缓存键时纳入 SKU、市场、币种及其他会影响业务价格的范围。所有来源必须使用同一可比较的发布代次，不能用请求返回顺序当数据版本。
2. 使用 `refresh(key)` 的路径在返回前拒绝低版或同版内容冲突，记录原因；不要把错误包装成成功的新报价。应用读缓存可保留短时旧值，但最终展示仍应检查上游绝对有效期，不能把缓存 TTL 当成锁价。生产 executor、刷新频率和实际调用超时需按依赖预算设置；例程用直接执行器和可控时钟测试逻辑，不建议用直接执行器跑网络请求。
3. 冷读要访问权威端，或用独立可信的最低发布代次检查副本，因为缓存被淘汰、应用重启后没有 `old`。上游能承受时，全部走权威端更简单。如果业务要求新版一发布就不读旧值，仅靠本地刷新版本比较不够，应校验发布指针或使用已验证的跨实例失效方案。

[官方刷新语义](https://github.com/ben-manes/caffeine/wiki/Refresh) · [3.3.1 LoadingCache 接口](https://github.com/ben-manes/caffeine/blob/v3.3.1/caffeine/src/main/java/com/github/benmanes/caffeine/cache/LoadingCache.java) · [3.3.1 发行版](https://github.com/ben-manes/caffeine/releases/tag/v3.3.1)

## 运行与核对

需 JDK 21、curl、sha256sum，从仓库根环境执行：

```sh
sh labs/caffeine-quote-refresh-version/verify.sh
```

2026-12-22 云端 Debian 13 Linux x86_64、JDK 21.0.13.1、Caffeine 3.3.1。用真实缓存和两个合成报价来源验证：

| 阶段 | 对照与结果 |
| --- | --- |
| 第 4 秒，缓存 v2 ¥219，落后来源回 v1 ¥149 | 无门禁倒退到 ¥149；有门禁拒绝刷新，仍显示 ¥219 |
| 第 7 秒，来源报 v2 但变成 ¥199 | 判为同版冲突，仍保留 ¥219 |
| 第 10 秒达原硬过期 | 对照仍保留 ¥149；有门禁已未命中，权威冷读 v3 ¥239 |
| 第 11 秒来源追到 v4 | 正常刷新为 ¥249 |

预期有两条刷新失败警告，成功依据为断言与退出码。没有验证真实 HTTP、主从复制、并发发布、多 JVM、数据库锁价或绝对业务截止；时间和报价来源为可控夹具。
