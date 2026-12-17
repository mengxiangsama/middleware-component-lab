# MySQL 活动首页回包丢了，按原请求拿回首版

**解决什么？** 活动列表首次 POST 已保存版本，手机没收到响应。重试时推荐已从 101、102、106 变成 104。用户只是重试，不是要刷新，仍应拿到原版本号、第一页和总数。

**怎么用？** 客户端发出首次 POST 前生成请求键，遇到超时或断线用同键重试。服务端以「已认证查看者＋请求键」唯一定位回执，核对规范化筛选和页大小。在一个 MySQL/InnoDB 事务里同时提交列表快照与回执。第一次返回 201；仍有效的同键同查询返回 200 和原版；改筛选或页大小返回 409；旧版过期返回 410，显式刷新才传新键取得新版。

同键并发、排队跨过截止时间或 Mac 运行方式见[并发与过期复核](#receipt-waits)。

## 接入活动查询入口

1. 在已有[活动快照](../mybatis-plus-activity-candidates/README.md#activity-snapshot)的创建服务加回执，不把上游候选变化当作客户端换查询。服务端应校验身份、筛选、页大小、键长度；规范化值必须覆盖影响结果的客户端字段。示例直接存两个规范化字段，不需要散列。
2. 用 [DDL](schema.sql) 建回执唯一键。用不覆盖原值的 UPSERT 占据该键，再锁定读取。只有没有已提交版本时才查询候选、保存有序 ID、总数和版本（示例总数由保存的 ID 数得出），再写回执并提交。出错时整笔回滚；返回首版之前不要释放幂等语义。客户端超时也继续用原键，不能在 HTTP 重试器里每次重新生成。
3. 在实现了按版读取的服务中，后续页仍用该服务的原版本。此例只提供首屏创建与重放。回执保留期和列表有效期需分开。删过期列表不级联删回执，否则同键重试可能创建新版。示例保留回执不实现删除；生产应定义最大重试窗口并保证该窗口内留有回执或拒绝凭证，如允许旧键过期后删除，应另定义如何识别并拒绝迟到旧请求。
4. 冻结的只是列表，不是领取资格，参与时重新校验。若业务要求下架立即隐去，需选实时查询或作废旧版，不能同时保证所有旧页字面不变。仅需一次计数和本页一致时，优先短事务，不额外写快照和回执。

## 2026-12-16 首版运行与核对

```sh
sh labs/mysql-activity-snapshot-receipt/verify.sh
```

首版运行环境为 Linux x86_64 非 root、Python 3.9+、pip、curl、dpkg-deb；固定 MySQL 8.0.46、PyMySQL 1.1.2 和 libaio，无需 Docker。2026-12-16 在 OpenAI 托管 Linux x86_64、CPython 3.12.16 实测，数据库走回环 TLS，客户端发真实回环 HTTP。

| 检查 | 结果 |
| --- | --- |
| 快照 INSERT 后、写回执前注入失败 | 两表均 0 行 |
| 提交后主动关 HTTP socket，客户端一字节头都未收到 | 改动候选后同键回首版，第一页 101、总数 3，表里仅 1 个版本 |
| 原键改筛选或页大小 | 409；主动刷新得 104，另一查看者同键也有独立版本 |
| 到期及清理后再用原键 | 两次均 410；未生成替代版本，显式刷新才新建 |

[启动脚本](verify.sh) · [事务与回环 HTTP 断言](verify_receipt.py) · [MySQL COMMIT](https://dev.mysql.com/doc/refman/8.0/en/commit.html) · [InnoDB 锁定读](https://dev.mysql.com/doc/refman/8.0/en/innodb-locking-reads.html)。合成候选、身份与逻辑时钟，该次未改旧 MyBatis-Plus 示例，未验证真实鉴权、回执清退、同键并发、主从延迟或真实下架策略。

<a id="receipt-waits"></a>
## 两个首屏请求同时到，等到旧版过期还要返回它吗？

**解决什么业务问题？** 第一个请求已经选出 101、102、106，但手机还没收到版本号。第二次点击先到数据库排队，这时推荐只剩 104。要区分第一次已提交、第一次已回滚、自己的等待已超时和快照已过期。

**建议怎么使用？** 需要取回同一次创建结果时，让客户端在发送前固定请求键，所有尝试共用。以**第一份成功提交的回执**为准。若已拿到版本号且原服务支持按版读取，后续页直接用该服务的原版本。接受重查时用[普通首屏创建](../mybatis-plus-activity-candidates/README.md#activity-snapshot)，可以省掉回执和同键争锁。

### 项目接入

- 在活动查询服务验明查看者、检查权限、规范化筛选后，用 [schema.sql](schema.sql) 中的 `(viewer, request_key)` 主键隔离操作。测试接口为 `POST /activity-snapshots`，头 `Idempotency-Key` 是 1 至 64 字节可见 ASCII，正文如 `{"category":"promo","size":1}`。示例只比较这两个查询字段，页大小 1 至 100，活动按 ID 排序，超过 200 条返回 422。实际筛选增加字段时同步扩展回执。推荐结果的变化不算用户改了查询。
- 每个请求使用独立空闲连接，连接已选好业务库。[first_page](verify_receipt.py) 自己开始并结束事务，不能混入调用方未提交的写入。用不改旧值的 UPSERT 串行占位，再锁定回执。已绑定则核对参数并锁定原快照，未绑定才计算候选、写快照并回填版本，随同一事务提交。超时或断线后用原键查结果。只有主动刷新才换键。
- 重放时等快照的 `FOR SHARE` 返回，再在持锁连接上**单独执行** `SELECT UNIX_TIMESTAMP()`。若锁前就取时间，甚至把取时写在会等待的同一条查询里，可能按等待前的时刻判断。快照缺失或此刻已到截止秒均返回 410。此约定以锁后复核为准，不保证响应到达手机时仍有效。新版的 300 秒从插入前取时算起。
- [回环服务器](verify_receipt.py)只为测试，用合成身份和断线开关。生产从认证上下文取查看者，不能开放测试开关。只在确认本次请求仍有权限时重放。列表不冻结参与资格。

最小调用片段适用于本例初始化候选后、该键尚未使用时的 `conn`。在独立测试库中，重复同键能取回同一版本，改页大小被拒绝。

```python
from verify_receipt import first_page

key = b"first-20261217-01"  # 本例固定。实际由客户端在同一次操作的所有尝试间保留。
created, original = first_page(conn, 10, key, "promo", 1)
retried, replay = first_page(conn, 10, key, "promo", 1)
assert (created, retried) == (201, 200)
assert replay == original and replay["ids"] == [101] and replay["total"] == 3
assert first_page(conn, 10, key, "promo", 2)[0] == 409
```

### 运行和结果核对

在仓库根执行。macOS arm64 使用 [MySQL 原生发行包](../mysql-commission-settlement/mysql-macos-env.sh)，需非 root 用户、Python 3.9+、pip、curl、tar、shasum。Linux x86_64 沿用[原依赖脚本](../mysql-commission-settlement/mysql-env.sh)。[启动脚本](verify.sh)使用独立临时目录和数据库，数据库与 HTTP 仅监听回环。测试需要启用 Performance Schema，观察锁使用测试实例内的权限。

```sh
sh labs/mysql-activity-snapshot-receipt/verify.sh
```

2026-12-17 在 macOS 26.5 arm64、CPython 3.13.7、MySQL Community 8.0.46、PyMySQL 1.1.2 上实测，含重新下载及复用已校验的本轮依赖。运行[两路 HTTP 与锁等待断言](verify_waits.py)。每次先暂停已写快照、尚未写回执的事务，将可见候选改为 104，发出另一请求，通过两条数据库连接的编号和主键锁等待记录确认阻塞，再让首笔提交或回滚。断线用例另核对服务端已完成创建并主动关闭连接，客户端未读到响应头。

```text
PASS empty snapshot replay total=0, explicit refresh ids=[301]
PASS receipt wait same: writer=201 follower=200 retry=200 ids=[101] total=3 new=1/1
PASS receipt wait dropped: writer=disconnected follower=200 retry=200 ids=[101] total=3 new=1/1
PASS receipt wait resized: writer=201 follower=409 retry=200 ids=[101] total=3 new=1/1
PASS receipt wait rolled-back: writer=503 follower=201 retry=200 ids=[104] total=1 new=1/1
PASS receipt wait timeout: writer=201 follower=503 retry=200 ids=[101] total=3 new=1/1
PASS activity_snapshot wait past expiry (arrival control): 200, no replacement
PASS snapshot_receipt wait past expiry (after locks): 410, no replacement
PASS activity_snapshot wait past expiry (after locks): 410, no replacement
PASS SQL: 7 selected receipts, empty list distinguished from purged snapshot
```

| 结果 | 怎么恢复 |
| --- | --- |
| 首笔提交，含提交后断线 | 后到的同键同查询复用 101、总数 3。改页大小返回 409，恢复原查询或明确发起新操作。 |
| 首笔写快照后主动回滚 | 排队者可以首次成功创建，此时只能选到 104，不能承诺找回没提交的 101。 |
| 排队者设置 1 秒锁等待，收到 MySQL 1205 | 显式回滚整笔，确认连接无在途事务，返回 503。退避后用原键重试。首笔成功时仍读到 101。 |
| 到期、快照被清理，回执保留 | 410 提示显式刷新。不以同键补建。已提交的空列表仍是有效结果，原键返回总数 0，新键才看到 301。 |

`new=1/1` 表示该组只新增一份快照、一条绑定回执。脚本在关闭实例前直接执行 [check.sql](check.sql) 核对七个指定键。对照 `empty` 有快照、总数 0 和 `first` 只有回执、总数 NULL。批次中其余测试键未纳入这七条。跨期实验把专用快照截止设为数据库当前秒加 4，实测等锁前取时会错误返回 200，分别卡住回执和快照时，锁后重新取时均为 410。原固定时钟用例单独核对截止前一秒和截止秒。

仅覆盖单机、合成数据和同库写入。未验死锁自动重试、回执清退后迟到的旧键、生产认证、主从切换或实际活动服务。[Java 翻页示例](../mybatis-plus-activity-candidates/README.md#activity-snapshot)用独立表和 UUID，未直接读取这里的整数版本。

参见 [MySQL UPSERT 加锁](https://dev.mysql.com/doc/refman/8.0/en/innodb-locks-set.html)、[锁等待关系](https://dev.mysql.com/doc/refman/8.0/en/performance-schema-data-lock-waits-table.html)、[日期和时间函数的取值时点](https://dev.mysql.com/doc/refman/8.0/en/date-and-time-functions.html)、[事务出错时的回滚范围](https://dev.mysql.com/doc/refman/8.0/en/innodb-error-handling.html)、[MySQL 8.0.46 官方用例](https://github.com/mysql/mysql-server/blob/mysql-8.0.46/mysql-test/suite/innodb/t/innodb.test)和 [PyMySQL 官方示例](https://pymysql.readthedocs.io/en/latest/user/examples.html)。
