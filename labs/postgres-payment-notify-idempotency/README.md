# PostgreSQL 支付通知：重复、冲突和新事件分开处理

## 解决什么业务问题？

渠道可能对同一笔支付重投，也可能出现同一事件 ID 绑定了不同金额或订单。只按订单号覆盖会把冲突认作成功，只按事件 ID 去重又挡不住同一已付订单收到另一个事件 ID 后第二次发货。目标是同一支付事件能安全重试、冲突保留旧记录、每笔订单至多新增一条待履约记录。

## 建议怎么使用？

能确认稳定的收款交易号、且每笔只归一单时，优先看[同时约束通知和交易](#pg-trade)。以下默认入口只知道通知 ID，保护范围限于每单。

1. 在进入数据库处理器前，按渠道合同验签、核对商户和支付状态，把金额从十进制文本**精确**转成整数分并明确币种。数据库例程只接收这样的已归一化输入，不提供真实支付回调接口。
2. 同一事务按订单 ID 锁定订单，核对订单金额和币种；用适合实际唯一范围的键记录通知。示例只有单一商户，键是 `(provider, event_id)`。使用唯一键和 `ON CONFLICT ... DO NOTHING`，用已有行比较订单、金额、币种：字段相同是重投，不同是冲突，绝不覆盖旧通知。
3. 仅 PENDING 订单可以原子迁移为 PAID，在同一事务插入待履约 outbox（订单 ID 唯一）。出现另一事件 ID 但订单已 PAID 或 CLOSED 时，此例记录待核查，不再履约。这不能判断渠道有没有发生第二次扣款；实际要走渠道查单、对账和人工规则，再按业务决定是否退款。事务提交后才向通知发送方确认已接收。
4. 脚本支持 Linux x86_64 和 macOS arm64。使用非 root 用户、Python 3.12 或 3.13、curl、pip、unzip、tar 和 SHA-256 工具。脚本校验固定 PostgreSQL 17.8 包且只启动独立回环实例，不接真实渠道。

```sh
sh labs/postgres-payment-notify-idempotency/verify.sh
```

## 实测与业务结果

2026-12-08，Debian 13 x86_64 / CPython3.12.16 / PostgreSQL17.8 / psycopg3.3.2；[verify.py](verify.py) 使用第三连接观察两个重复通知用例实际等待同一订单行锁。相同通知产生一条 outbox；不同事件命中已付订单进入待核查，不产第二条。变金额、换订单复用同一事件、错币种被拒。已关闭仍保持 CLOSED；异常模拟在提交前退出，另一连接读到 PENDING 且找不到 inbox 和 outbox，重试成功后仅一条。只验证数据库路由和待履约记录，不验证第三方签名、真实支付扣款、履约消息发送或跨系统恰好一次。

见 [支付回调重复与冲突](../../docs/scenarios/payment-notify-idempotency.md) · [PostgreSQL INSERT 与冲突](https://www.postgresql.org/docs/17/sql-insert.html) · [PostgreSQL 行锁](https://www.postgresql.org/docs/17/explicit-locking.html#LOCKING-ROWS)

<a id="pg-trade"></a>
## 换了通知号，同一笔收款能让两张订单都进入履约吗？

**建议怎么使用？** 若同一渠道商户下有稳定的成功收款交易号，且一笔只付一单，采用 [支付场景中的交易号方案](../../docs/scenarios/payment-notify-idempotency.md#pg-trade)。接入前独立核对渠道状态、商户订单参考、金额与币种。数据库只保证一笔收款不会分给两单。若第一条证据就绑错订单，仍需查单和人工裁决。

### 运行和验收

从仓库根目录运行，使用非 root 用户、Python 3.13、pip、curl、unzip、支持 xz 的 tar 以及 shasum 或 sha256sum。[脚本](verify.sh)下载并核对 PostgreSQL 17.8 二进制包，按 [requirements.txt](requirements.txt) 安装临时驱动，在随机回环端口启动空库。需要离线运行时，可指定 `LAB_POSTGRES_ROOT` 指向含 `bin/initdb` 的 17.8 解包目录，`LAB_PSYCOPG_DIR` 指向已备好的 psycopg 及二进制驱动目录。脚本不接收现有数据库地址。

```sh
sh labs/postgres-payment-notify-idempotency/verify.sh --trade
```

先回归原入口，再运行 [verify_trade.py](verify_trade.py)。对照组刻意丢掉 T1，只把两条不同的通知和两张 19.90 元订单 X、Y 传给原入口，实际产生两条待履约。新路径用独立的四张表。下面是 **2026-12-22 北京时间** 在 macOS 26.5 arm64、Python 3.13.7、PostgreSQL 17.8、psycopg 3.3.2 的输出摘录。在线下载一次、预取依赖三次均通过，默认入口另跑通过。

```text
CONTROL event-only: T1 omitted, X and Y both PAID, outbox=2
PASS A/B: blocked on INSERT INTO pay_trade, commit -> trade-conflict
PASS T1: A PAID, B PENDING, 2 notices, 1 outbox; replay returns ACCEPTED
PASS D/E: blocked on INSERT INTO pay_trade, rollback -> ACCEPTED
PASS H/T5: lock timeout 55P03, no committed trade
PASS F/G: blocked on INSERT INTO pay_notice, commit -> event-conflict
PASS H/H: blocked on FOR UPDATE, commit -> REVIEW
PASS H/nh/T5 retry: accepted once after G rolled back, T7 for review
PASS reconnect: notices=12 trades=9 outbox=6 review=A/T2,C/TC,H/T7; C CLOSED
temp_removed=True
```

### 接入回调处理器

1. 用[新建表脚本](trade.sql)理解约束。示例中订单 ID 全局唯一，交易号与通知号分别按渠道和商户分组，文本以 `COLLATE "C"` 精确比较。采用前先核对渠道合同。同号跨商户、跨渠道允许独立入账。订单号和金额相同也不能推定同一笔收款。
2. 每个已核实的成功回调调用一次 [record(conn, payment)](capture.py)，传入空闲的 psycopg 自动提交连接。函数显式开一个 READ COMMITTED 事务，按订单锁定并核对原始应付分值、币种、渠道和商户。交易登记遇到唯一冲突时，用下一条 SELECT 读取已提交的绑定。订单、金额或币种不符则抛出冲突。不能依赖同一条 INSERT 的快照读到并发赢家。
3. 通知表只引用不可变的交易记录，交易保存订单、分值、币种和首次判定。`same-event` 表示原通知，`same-trade` 表示换号通知，两者都返回原判定。新交易只有在订单待付时才写 `ACCEPTED`、推进 PAID 并插入 `pay_outbox`。已付或关闭的订单只留一笔 `REVIEW`，核查按交易取数，避免每条通知都开工单。已关闭的订单保持 CLOSED。
4. 在事务外捕获 `Conflict`，保留原记录并转异常处置。若通知撞到另一笔交易，必须连刚插入的交易一起回滚。入账确认等事务提交后再发送。提交回执不明时按原请求重放并核对既有结果。锁超时与业务冲突分开处理，前者可按剩余时间退避后重开整个短事务，不能换号绕过。

### 为什么重试后不会多占一笔？

- 观察连接通过 `pg_blocking_pids` 和 `pg_stat_activity` 核对实际阻塞语句。A 占住 T1 后提交，B 的不同通知被拒，未留 B 的通知。A 自己换号重投后才有第二条通知。D 若回滚，等待同笔 T3 的 E 能正常接手。
- F、G 用同一通知号申报两笔交易。G 暂时占有 T5，等待 F 的通知键。H 使用另一通知申请 T5，120 毫秒锁等待超时报 `55P03`。F 提交，G 因通知冲突回滚，H 才能用原号 nh 和 T5 成功。H 的另一笔 T7 等待订单行，随后转核查。120 毫秒仅用于制造竞争，限制的是单次取锁等待。
- 最终新连接核对六个待履约订单 A、E、F、H、M、P，三笔待核查 A/T2、C/TC、H/T7，B、D、G 仍待付。M、P 分别换商户、渠道复用原编号。断言也覆盖错误商户、币种、金额和空交易号。

本例假定所有写入方遵守同一套规则，交易和通知持续保留。原入口与新入口用于对照，不能并行处理同一批订单。旧库需先核清历史绑定和已有待履约记录，再统一切换。未验旧表迁移、真实签名与查单、网络丢包、外部投递、实际扣款或退款。下游消费仍需独立去重。

参考 [唯一键等待](https://www.postgresql.org/docs/17/index-unique-checks.html)、[READ COMMITTED](https://www.postgresql.org/docs/17/transaction-iso.html)、[PostgreSQL 17.8 并发测试](https://github.com/postgres/postgres/blob/REL_17_8/src/test/isolation/specs/insert-conflict-do-nothing.spec)、[锁超时](https://www.postgresql.org/docs/17/runtime-config-client.html)、[错误码](https://www.postgresql.org/docs/17/errcodes-appendix.html)和 [psycopg 事务](https://www.psycopg.org/psycopg3/docs/basic/transactions.html)。
