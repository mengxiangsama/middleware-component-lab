# Memcached CAS 防止库存展示缓存的并发覆盖

## 在项目中解决什么问题

商品页从 Memcached 读取库存展示值，MySQL 的库存表提供下单核验和扣减依据。两个后台任务同时更新同一个缓存键时，可能都读到 10，各自算出 9，然后都用 `set` 写入。两次写入均成功，页面却只看到一次扣减。Memcached 的 CAS 会把缓存项的版本和写入条件一起检查，发现另一任务已经修改过这个键时拒绝旧写入。[Memcached 文本协议](https://docs.memcached.org/protocols/basic/)

## 怎么与 MySQL 一起用

1. 在 MySQL 事务中校验并更新实际库存。商品页按 SKU 读取带 TTL 的展示缓存，缺失时查询 MySQL，然后用 `add` 回填仍然缺失的键。
2. 提交后更新缓存展示值。并发任务用 `gets` 读取数量和 CAS 标识，按业务规则基于这次读取计算新数量，用 `cas <key> <flags> <ttl> <bytes> <cas-id>` 提交。`STORED` 表示更新成功，`EXISTS` 表示应重新读值和标识再计算，`NOT_FOUND` 表示键已缺失。[Memcached 1.6.46 协议细节](https://github.com/memcached/memcached/blob/1.6.46/doc/protocol.txt)
3. 给 `EXISTS` 重试设置次数上限，超限后交给后台刷新。收到 `NOT_FOUND` 时按第一步重新读取并[竞争回填](#refill-race)。若新值可能已经包含本次扣减，即使收到 `EXISTS` 也不能盲目减一，应重新核对权威快照。使用消息驱动的增量更新时，在业务侧处理重复事件和乱序。CAS 保护一次缓存读改写，库存是否可售由 MySQL 判定。

示例固定两个 worker 的执行顺序，保证它们在任何一个 worker 写入前都读到了同一个版本。脚本只验证 Memcached 的并发与失效行为。

## 怎么运行和验证

以普通用户在 macOS 或 Linux 上准备 Python 3、Bash、C 编译器、Make、`curl`、`shasum` 和支持 gzip、xz 的 `tar`。在仓库根目录运行以下命令，按固定摘要下载并构建 Memcached 及其构建依赖。脚本在临时目录构建，结束后移除下载文件和产物。[Memcached 下载](https://www.memcached.org/downloads) · [libevent 2.1.13](https://github.com/libevent/libevent/releases/tag/release-2.1.13-stable) · [pkgconf 3.0.11](https://github.com/pkgconf/pkgconf/releases/tag/pkgconf-3.0.11)

```sh
bash labs/memcached-cas-stock/build-and-verify.sh
```

已经有 Memcached 可执行文件时，可以直接运行协议测试并传入它的路径。

```sh
python3 -B -u labs/memcached-cas-stock/verify.py --binary /path/to/memcached
```

测试通过权限为 `0600` 的临时 Unix socket 建立两条独立连接，每次成功写入都设置 60 秒 TTL。脚本结束后关闭 Memcached 并清理 socket。

| 验证步骤 | 实测结果 |
| --- | --- |
| 两条连接都读到 10，再各用 `set` 写入 9 | 两次均返回 `STORED`，最终值为 9，丢失一次扣减。 |
| 两条连接用 `gets` 读到 10 和同一个 CAS 标识 | A 的 `cas` 返回 `STORED`，B 用旧标识写入返回 `EXISTS`。 |
| B 重新执行 `gets`，再用新标识提交 | B 读到 9，重试返回 `STORED`，最终值为 8。 |
| A 删除键后，B 用此前的标识提交 | 返回 `NOT_FOUND`，随后 `get` 仍未命中。 |

2026-12-03 实测环境为 macOS 26.5 ARM64、Apple Clang 21、Python 3.13.7、Memcached 1.6.46 和 libevent 2.1.13。[Memcached 1.6.46 发布说明](https://github.com/memcached/memcached/wiki/ReleaseNotes1646)

<a id="refill-race"></a>
## 失效后两个任务同时回填，慢请求会覆盖新库存吗？

商品页只需要尽量复用已有展示值时，在缓存适配器接入 [refill 和 verify_refill](verify.py)。传入已提交的库存总量，不能再减去本次订单数量。键不存在才允许 `add`，写入设置 60 秒 TTL。若读回的是其他任务的数量，不能由此推断哪张订单已经扣减。选型见[库存展示防乱序](../../docs/scenarios/stock-display-out-of-order.md#refill-race)。

从仓库根目录运行上面的[构建脚本](build-and-verify.sh)，或用已有二进制运行 `verify.py --binary`。核对退出码 0 和最后三行。初始为 10，删除后旧令牌写入失败。两个连接按指定顺序提交预设快照。

```text
refill: NOT_FOUND -> B STORED 8 -> A NOT_STORED, old CAS EXISTS, final 8
stale first: A STORED 9 -> B NOT_STORED, final 9
isolated repair: DELETED -> fresh STORED, final 8
```

1. B 先填 8。A 的 9 被拒后重读得到 8，删除前的令牌也不能改写重建的键。若重读前键又消失，函数返回空值，由调用方限制回源次数。连接超时结果未知时丢弃该连接，重新核对库存。
2. A 先填 9。即使 B 的 8 更新，`add` 仍失败。重复回填不会自动纠正旧值。仅在写者已停且确认过期时演示删除后重载 8，并发时无条件删除可能误删新值。线上可等待过期后重新查库，不能等的读请求直接查主库。

2026-12-25 在 macOS 26.5 arm64、Apple Clang 21、Python 3.13.7 上按脚本校验摘要并构建 Memcached 1.6.46、libevent 2.1.13、pkgconf 3.0.11，独立启动两次，原有断言及上述三步均通过。没有联调 MySQL、真实订单或测试网络超时、重读前再次驱逐与并发删除。[文本协议原文](https://raw.githubusercontent.com/memcached/memcached/1.6.46/doc/protocol.txt) · [上游 CAS 测试](https://raw.githubusercontent.com/memcached/memcached/1.6.46/t/cas.t)
