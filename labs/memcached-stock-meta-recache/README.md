# Memcached Meta：冷库存缓存只让一个请求回填，别把占位当缺货

## 这个组件在项目中解决什么问题

几个商品页请求同时发现 SKU 缓存缺失。如果都回源会放大库存服务压力。如果把别人正在加载的空占位直接展示成库存 0，又会误报售罄。需要区分回填者、等待者和真实的 0，防止迟到的旧结果覆盖新缓存。

## 怎么使用

1. 用支持 Memcached Meta 协议的客户端，获取值和 CAS，并用短时 `N` 在未命中时创建标记，例如：

```text
mg sku-000021 v c N10
```

2. 返回的 `W` 表示本次可以回填；`Z` 表示别人已取得本次回填机会。空占位不是业务值。回填者实际查权威库存，再向对应 CAS 写入结果，例如 `ms sku-000021 1 T30 C<刚读到的CAS>`，下一行发送单字节 `7`。返回 `EX` 时旧写不应覆盖，重新读取。
3. 等待者按业务提供有界等待或返回“库存刷新中”；超时时是否回源须另有容量策略。明确字符串 `0` 是一个字节的合法售罄值。缓存回填不用于实际扣库存，不是保证永不重复回源的分布式锁，别依赖占位永远存在。

从仓库根目录执行，需真实 Memcached 与 Python 3，无第三方 Python 包：

```sh
MEMCACHED_BIN=/path/to/memcached python3 -B labs/memcached-stock-meta-recache/verify.py
```

实测 Debian 13 x86_64 / Memcached 1.6.38 / CPython 3.12.16，两条真实连接共享同一冷 SKU，依次获得 W/Z 和相同 CAS。胜者写 7 后两边可读，旧 CAS 想写 2 返回 EX、值仍为 7；真实 0 和占位不同。只验回环实例 与合成缓存，不涵盖真实数据库、驱逐、占位过期、故障转移或多节点。

参考：[Memcached Meta 官方文档](https://docs.memcached.org/protocols/meta/) · [Memcached 1.6.38 协议](https://github.com/memcached/memcached/blob/1.6.38/doc/protocol.txt)
