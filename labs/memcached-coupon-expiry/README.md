# Memcached 里的领券活动写成功就消失，停领后又回来了

**解决什么业务问题？** 运营配置了 45 天活动。第一次写入返回 `STORED`，紧接着却查不到。改正到期参数后，运营提前停领并删除缓存，一次较慢的查询又把旧文案写了回来。旧页面还可能继续提交领取。

**建议怎么使用？** 规则很短、查库成本低时，直接读活动表。已有 Memcached 且文案值得缓存时，把截止换成协议接受的时间，用活动号和版本定位文案。由权威库决定是否展示入口，领取时在写事务中再查一次。缓存命中、未命中和删除成功都不能决定能否发券。

[返回发券场景](../../docs/scenarios/coupon-claim-quota.md#campaign-cache) · [入口脚本](verify.sh) · [协议对照](verify.py) · [查询和领取](campaign.py) · [建表与双连接断言](verify_campaign.py)

## 一条命令核对

从仓库根以普通用户运行。需要 Bash、curl、tar（支持 gzip 和 xz）、C 编译器、GNU Make、Python 3.11+ 和内置 SQLite 3.38+（需 `unixepoch()`、STRICT 表及 Python 的 SQLite 错误码）。需要能下载官方源码包，无需 Docker。

```sh
python3 -c 'import sys,sqlite3; print(sys.version.split()[0],sqlite3.sqlite_version)'
bash labs/memcached-coupon-expiry/verify.sh
```

脚本用 Python 标准库核对三个归档的固定 SHA-256，在临时目录编译。只启动一个 127.0.0.1 随机端口的 Memcached，禁用 UDP，写入前检查 PID 和版本。SQLite 使用同一临时文件的两个连接。退出后移除实例与文件。不要用 Python 优化模式运行断言。

## 先查过期参数

文本协议非零相对秒数最多 30 天。超过这个界限按 Unix 秒解释，0 表示不按时间过期。短 TTL 配合未命中重查适合允许周期性回填的场景。确实要覆盖远期截止时，传绝对秒，核对客户端是否自动换算、时钟是否一致。例程按服务器 `stats time` 构造协议对照，对 `set` 之后的实际键执行 `mg key t` 读取剩余秒数。

| 写入参数 | 真实回读 |
| --- | --- |
| `2592000` | 约 30 天 |
| `2592001` | 写成功，立即未命中 |
| `3888000`（误把 45 天当相对秒） | 写成功，立即未命中 |
| 服务器当前 Unix 秒加 `3888000` | 读到原文，约 45 天 |

<a id="campaign-cache"></a>
## 停领时旧查询仍在回填

**接在哪里？** 发布端更新 SQLite 的 `campaign`，查询端调用 [page](campaign.py) 返回版本与文案，领取控制器把登录会员、活动、请求号和页面版本交给同文件的 `claim`。Memcached 只放可重建的展示内容。示例用两种短文案代表规则，未测缓存收益。

1. **发布。** 活动 7 的第 1 版开放，文案为 `save-10`。停领、重开、改截止或改文案都在一次更新中严格增加版本。[建表脚本](verify_campaign.py)用触发器拒绝未推进版本的更新。这一基础流程假定单发布者、活动号全局唯一且不复用。多人操作见[按审批版本发布](#publish-review)。禁止通过删除重建、替换行或回档复用缓存版本。
2. **展示。** 按当前数据库时间检查启用状态与截止，读取 `coupon:7:v1`。未命中时只取这一版文案，按绝对截止秒回填。超过本例保守的有符号 32 位时间范围时跳过回填。返回前再查当前状态，途中停领或改版则抛出 `RefreshRequired`。丢弃结果并重新加载，连续变化时限制刷新次数。每次展示仍要查权威库两次。已发给客户端的页面无法追溯撤回。
3. **领取。** 用新连接、`isolation_level=None` 和 Python 传统事务控制。展示不得跨缓存 I/O 持有读快照。领取先 `BEGIN IMMEDIATE`，查同活动同会员的已发记录。同请求同版本返回原券，改版本返回 `conflict`，换请求返回 `already_claimed`。没有回执才在写锁内按数据库当前秒检查启用且未到截止，再比较版本，最后插入并提交。资格以检查时刻为准，未保证提交时仍未到期。
4. **恢复。** 写忙时结束本次尝试，按请求预算稍后用原参数重试。原请求已提交就返回同一张券。未发券且已停领返回 `closed`，已重开但页面过旧返回 `stale`，刷新获用户确认后再用新请求。停领不回收已发券。缓存故障不能授权发券，本例将协议和连接错误上抛，未实现断网降级。数据库不可核实时暂停新领。

## 结果怎样核对

运行命令会执行下表的业务断言。测试在真实缓存读写之间安排第二个 SQLite 连接提交变更，控制先后顺序。没有真实运营系统或移动端参与。

| 输入与交错 | 预期及实测 |
| --- | --- |
| 只改文案不升版 | 触发器拒绝，原文仍是 `save-10` |
| 会员 101 领券成功。第 1 版未命中后，运营持写锁停领，第 2 版提交，删掉无版本键，旧读才写回 | 无版本键重新读到 `save-10`。带版本的请求丢弃旧结果，重查隐藏入口。102 先收到 `SQLITE_BUSY`，重试为 `closed`。101 重放仍是券 1，总数为 1 |
| 第 3 版重开，第 1 版仍在缓存 | 102 旧页被拒，新版及删键重填均为 `save-5`。101 原号改版冲突。另一次停领回滚后 102 取得券 2，换号不能再领 |
| 命中第 3 版期间，运营缩短截止并改为第 4 版 | 旧结果被丢弃，缓存仍有文案，103 用新旧版都不能领 |
| 活动 8 在第 1 版自然到期，期间没有写入 | 到期前页面可见，等数据库时钟到达截止后隐藏，领取为 `closed` |

重开 SQLite 文件后，102 原请求仍取回券 2。[自动核账](verify_campaign.py)执行 `SELECT id,member,revision FROM coupon ORDER BY id`，输出应含以下两行。

```text
PASS natural deadline: unchanged v1; page hidden; claim closed
PASS SQLite 3.50.4: expired with live v3; reopened database; receipts=[(1, 101, 1), (2, 102, 3)]
```

2026-12-20，macOS 26.5 arm64、Apple Clang 21、GNU Make 3.81、CPython 3.13.7、SQLite 3.50.4、Memcached 1.6.46、libevent 2.1.13、pkgconf 3.0.11。原脚本在这台 Mac 的 `sha256sum -c` 读取标准输入时失败，改用相同固定摘要后复验。2026-12-07 的 Debian 13 [历史记录](../../docs/maintenance-log.md)只覆盖协议过期边界。

仅验证单进程、单文件、可信缓存、固定 ASCII 文案及每活动每会员一张。未测多租户、集群、缓存逐出、线上并发吞吐、灾备回档或真实核销。有限总量另见 [MySQL 配额事务](../mysql-coupon-claim-quota/README.md)，本例没有联调 MySQL，不能将两个库的独立提交视为一次原子发放。

[Memcached 文本协议](https://docs.memcached.org/protocols/basic/) · [1.6.46 到期测试](https://github.com/memcached/memcached/blob/1.6.46/t/expirations.t) · [Meta 协议](https://docs.memcached.org/protocols/meta/) · [SQLite 事务](https://www.sqlite.org/lang_transaction.html) · [SQLite 隔离](https://www.sqlite.org/isolation.html) · [日期函数](https://www.sqlite.org/lang_datefunc.html)

<a id="publish-review"></a>

## 同一活动同时有人停领、有人改文案，如何避免旧稿重开？

**解决什么业务问题？** 两人都按开放的 v1 编辑。甲先停领，乙保存的完整草稿仍写着开放。只要求新版号递增，乙照样能把 v2 改成开放的 v3。删缓存也修不好已经写错的活动表。

**建议怎么使用？** 在单机 SQLite 运营后台让所有写入者走 [publish](campaign.py)。每次审批绑定当时读到的版本、目标启停、绝对截止秒和完整文案。SQLite 裁决发布并保存回执，Memcached 仍只缓存按版本隔离的文案。无需缓存时可以直读库。若重点是控制多实例发券总量，另看[配额事务](../../docs/scenarios/coupon-claim-quota.md#lifecycle-global-quota)。

用 [SCHEMA 与 connect](verify_campaign.py) 初始化示例库。已有同结构库只在迁移时执行一次 `RECEIPTS` 建表。请求使用独立空闲连接、传统事务控制和 `isolation_level=None`，示例限正整数 ID、0/1 开关和 256 字符内的非空可打印 ASCII 请求号及文案。以下在实验目录运行，演示全新内存库的写端。

```python
from contextlib import closing
from campaign import RECEIPTS, publish
from verify_campaign import SCHEMA, connect

with closing(connect(":memory:")) as db:
    db.executescript(SCHEMA + RECEIPTS)
    end, = db.execute("SELECT closes_at FROM campaign WHERE id=7").fetchone()
    print(publish(db, 7, "stop", 1, 0, end, "paused"))
    print(publish(db, 7, "edit", 1, 1, end, "offer-B"))
```

1. 预期先得到 `('published', 2)`，再得到 `('stale', None)`。写事务先查活动和请求号，未命中才按活动号与审批版本条件更新，回执同事务提交。数据库繁忙时关闭连接，限次退避后重试原请求。
2. 版本不匹配或活动不存在时停止。重读并重新审批，用新请求号提交。禁止自动换成最新版本重试。若改稿先赢，停领也可能被拒，必须核实当前状态，本例没有紧急停领优先级。
3. 提交响应丢失后同号同内容查回历史版本，不能把该回执当作当前状态。同号改内容返回冲突。只保存成功回执，不得复用请求号或清理仍可能重试的记录。发布后按原流程重新查页，领取仍在写事务复核。误发布用新审批纠正，不能倒退版号。

从仓库根执行 `bash labs/memcached-coupon-expiry/verify.sh`，依赖见页首。[双连接断言](verify_publish.py)与[本机实例入口](verify.py)使用独立活动 9。2026-12-24 在 macOS 26.5 arm64、CPython 3.13.7、SQLite 3.50.4 和 Memcached 1.6.46 联调。关键输出如下。

```text
PASS unchecked increments reopened v3 (rolled back)
PASS busy commit: v1, receipts=0
PASS stop v2: stale draft rejected, cached v1 hidden, claim closed
PASS reviewed v3: stop replay=v2, conflict rejected, receipts=2, coupons=[3]
```

计数来自 SQLite 回执表和券表。原 v1 键仍在，但停领后页面隐藏，领券返回关闭。重新审批开放 v3 后，旧请求只返回 v2 回执，旧页被拒，新页领到唯一一张券。锁竞争用独立读连接阻塞提交，验证回滚后既未升版也无成功回执。仅测单进程内两个真实连接的受控交错。未测跨机、权限审批系统、灾备回档、并发吞吐或 MySQL 多发布者。

官方参考　[写事务](https://www.sqlite.org/lang_transaction.html) · [条件更新](https://www.sqlite.org/lang_update.html) · [协议](https://raw.githubusercontent.com/memcached/memcached/1.6.46/doc/protocol.txt) · [命令示例](https://raw.githubusercontent.com/memcached/memcached/1.6.46/t/expirations.t) · [事务示例](https://docs.python.org/3.13/library/sqlite3.html)
