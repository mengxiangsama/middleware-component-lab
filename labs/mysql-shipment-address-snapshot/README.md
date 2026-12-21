# MySQL：默认收货地址修改，不重定向已经确认的发货单

**解决什么业务问题？** 这单已确认寄到 A，会员后来把默认改成 B。重试或换 Worker 不能寄 B。如果确实要改这张单，旧队列消息不能在改址成功后仍提交 A；也不能在旧请求结果未知时再对 B 新建一张。

**建议怎么使用？** 默认是给以后选地址的值，不是已有发货单的地址。接单时保存完整可履约快照或可辨认的不可变版本引用，发货 Worker 只读确认版本。确实允许改某张单时，改址与建立承运意图都锁同一发货行；只允许在 QUEUED 且版本匹配时改。

```sh
sh labs/mysql-shipment-address-snapshot/verify.sh
```

如用本机 Docker 和 MySQL 8.4.13，见[补扫与回归命令](#bounded-sweep)。上面的脚本适用 Linux x86_64 非 root、Python 3、pip、curl、dpkg-deb、sha256sum。脚本复用[隔离 MySQL 依赖](../mysql-commission-settlement/mysql-env.sh)，只起回环 TLS 实例。例程仅使用 A/B/C 代号，[建表](schema.sql)与[流程代码](check.py)可直接跑。

1. 发货服务确认时按会员和渠道校验地址，原子保存发货单和版本 1。生产不要用指向可变地址本的主键冒充快照；若渠道地址 ID 有作用域，需随渠道和商户保存，不能跨平台复用。实际地址必须最小化保存、读取和日志暴露。
2. 订单专属改址需要重新鉴权、审核窗口及确认地址。请求携带预计版本，事务内锁发货行：若仍可改，追加新版本后更新当前版本，重新安排使用新版本的任务；仅修改会员默认地址不走这条路径。任务派发需有事务内待发量或补扫，本例未实现 Broker/Outbox。
3. Worker 收到发货号、版本和稳定操作 ID，先短事务锁发货行、校验版本、保存唯一承运意图才交接。旧版本拒绝。新版本只有在旧意图没建立且已确认新地址的情况下建立；不长时间持锁等网络。已存在的同号同版本只读状态，不重新下单；同号改版本／改发货单拒绝。
4. 如 Worker 先占到，后续改址返回待核对；超时或崩溃不能靠新地址重建。查原引用，是否能补发/改址必须用真实渠道规则核实。该示例的 HANDOFF 是**本地意图已保存**，不证明实际已发送；UNKNOWN 也不等于未下单。

2026-12-12，托管 Debian 13 x86_64、CPython 3.12.16、PyMySQL 1.1.2、MySQL 8.0.46 InnoDB／TLS：

| 对照 | 实际结果 |
| --- | --- |
| 先接单 A，再改默认 B/C | 原单与原键重放仍取 A，新接单按确认时的 B；无默认记录不安排发货 |
| 订单专属改址先拿锁 | 观测到旧任务等行锁；发布 B 为版本 2 后，旧版本建意图为 0，新授权操作才绑定 B |
| Worker 先拿锁 | 观测到改址等同一行锁，先建的意图保留 A；进入 UNKNOWN 仍只能读原引用，换号和改址都被拦 |
| 身份碰撞 | 非本会员不能编辑；旧 ID 改版本或跨发货单复用拒绝，最终只有四条意图 |

未接真实地址、渠道、用户账号、队列投递、补扫、并发主从切换、承运商调用或标签更改。设计参考：[InnoDB 锁定读](https://dev.mysql.com/doc/refman/8.0/en/innodb-locking-reads.html) · [MySQL UPDATE](https://dev.mysql.com/doc/refman/8.0/en/update.html) · [订单自己的收件地址](https://help.shopify.com/en/manual/fulfillment/managing-orders/editing-orders/customer-details)（仅概念对照）。

<a id="destination-sweep"></a>

## 改址已经提交，但新版本任务没送到

**解决什么问题？** 旧 Worker 带 A 的版本 1，用户已把该单改到 B 的版本 2。如果新提醒漏了，正确拒绝旧消息会保护地址，却可能让订单一直没人处理。

**建议怎么使用？** 当同库允许少量调度延迟，用 MySQL 的当前待发货状态做独立补扫；消息只是加速。只回收 `QUEUED`，扫描读到的版本仍要到原意图事务锁行复核。已有消息系统且要求及时唤醒时，可另加事务内 Outbox；结果未知的承运请求不在扫描范围，继续用原引用对账。

1. 在发货服务加 `(state, shipment_id, revision)` 索引和 [候选扫描](sweep.sql)，按发货号有界分段。调度要给后续页预算，推进扫描位置直到本轮扫到末尾，再回到起点；临时位置不是完成凭证，不跨轮永久跳过更早的待发单。 首单等锁或新单持续填满下一页时，改用[有固定终点的补扫](#bounded-sweep)。
2. Worker 对每个发货号和版本生成稳定操作 ID，复用 [原意图事务](check.py)。版本改了则不建旧意图；并发或重复调用只读现有结果。这里成功仅指写本地承运意图，后续真正发送或查原引用需独立可靠机制。
3. `sh labs/mysql-shipment-address-snapshot/verify.sh --sweep`。需要 x86_64 Linux、Python 3/PyMySQL 1.1.2，运行隔离 MySQL 8.0.46/InnoDB/TLS。

2026-12-15 实测：改址写了一半时另一连接仍见版本 1，回滚后无草稿。正式改 B 后故意不发新提醒，旧任务不能建 A 意图；独立扫描为该单只建一条版本 2/B 意图，另两单仍取 A；下一次扫描为空，重复调用返回原结果。未运行持续调度、真实 Broker、外部接口或寄件；不是 Outbox 联调。参照 [MySQL 当前读与事务隔离](https://dev.mysql.com/doc/refman/8.0/en/innodb-transaction-isolation-levels.html)。

<a id="destination-jetstream-wakeup"></a>

## 改址已提交，怎样用 JetStream 提醒发货，又不让旧任务寄回 A？

**消息只传发货号和地址版本，不传实际地址，也不代替发货授权。** 改址、写新地址快照和待发提醒在同一事务；Worker 收到通知仍回 MySQL 核对当前版本。能接受扫表延迟时，[纯 MySQL 补扫](#destination-sweep)更简单。用了 Broker 也建议保留补扫，因为 PubAck 不证明业务意图已入库。

1. 新建[待发提醒表](destination-wakeup.sql)，API 做完改单权限校验后调用 [edit_and_queue](destination_wakeup.py)。只有原单仍可编辑、版本匹配才一起提交快照与待发提醒，回滚不能漏出新提醒。线上实现将两个写入显式放进同一服务事务；示例复用原改址入口的事务内挂点。
2. 串行发送者按原发货号和版本投递，收到 JetStream PubAck 后标记本地已发。两步之间失败会再次投递同键；不能把这个标记当作消费完成。并行发送者要另外加领取代次、退避与对账，本例未验。真实保留期或消息被淘汰仍用待发单补扫。
3. Worker 调用 [consume](destination_wakeup.py) 复用原 `prepare`。旧版本不创建意图，新版本由 MySQL 短事务生成唯一操作号，并绑定地址快照；事务提交才 ACK。失败按原版本重试。收到同号是读回原意图，即使状态 UNKNOWN 也只能按原引用核对，不能重新寄件。坏消息或未在本例覆盖的结果需另外隔离并检查，不能全部直接 ACK。
4. 核对 `shipment_destination` 中旧 A 和新 B 快照均留档、`handoff_intent` 只含一个版本 2 的 B 意图。意图只是确保接下来只能用原操作号，不等于承运商已接单。

Linux x86_64 非 root、Python 3.12/pip、curl、dpkg-deb、tar、sha256sum。从仓库根运行：

```sh
sh labs/mysql-shipment-address-snapshot/verify.sh --wakeup
sh labs/mysql-shipment-address-snapshot/verify.sh
sh labs/mysql-shipment-address-snapshot/verify.sh --sweep
```

**2026-12-18 云端实测**：Debian 13.7 x86_64、MySQL 8.0.46、NATS/JetStream 2.15.3、PyMySQL 1.1.2、nats-py 2.13.0。[业务断言](verify_wakeup.py)验证新地址回滚没有提醒、真实 PubAck 后标记失败又投一条、旧 A 无意图、B 消费中回滚后 JetStream 真正重投，最终唯一 B 意图。随后同版重复只读回 UNKNOWN；不能再改成 C。仅代号及本地真组件，没有真实寄件、承运商、线上权限、队列淘汰与多进程调度验证。

官方资料：[JetStream ACK 与重投](https://docs.nats.io/learn/jetstream/ack-responses-and-redelivery) · [MySQL 锁定读](https://dev.mysql.com/doc/refman/8.0/en/innodb-locking-reads.html)。

<a id="bounded-sweep"></a>

## 改址卡住首单，后面的发货单也要等吗？

**解决什么业务问题？** 发货单 201 正从 A 改到 B。补扫查到的仍是 A，若第一单等待行锁直到超时，202 即使能发也没人处理。即使跳过 201，若一直有大号新单填满下一页，单向游标也可能一直不回头。

**建议怎么使用？** 允许不同发货单独立推进时，把一次补扫分成有固定终点的若干页，只在争用发货主键行时跳过。结束后另起一轮，重新读取跳过的单。低争用、能等锁的队列可用[简单补扫](#destination-sweep)。要求严格顺序时应串行处理同一业务组，前单未解决就暂停该组。等锁本身不能保证多入口有序。需要及时提醒时保留 [JetStream](#destination-jetstream-wakeup)，两条路径共享意图事务。

### 接入发货 Worker

1. MySQL 使用[原表](schema.sql)，发货号约定为正的、有符号 BIGINT。沿用 `shipment(state, shipment_id, revision)` 索引，未建时执行 `ALTER TABLE shipment ADD INDEX sweep_queue(state,shipment_id,revision)`。本例的新轮次会拒绝待发集合中非正的发货号。不要复用单号。
2. 调度器为每个扫描任务持有一个位置。用独立的 PyMySQL 自动提交连接，从主库读当前待发单号范围。首轮起点为 0，上限取当时最大待发号。之后每次调用[扫一页](bounded_sweep.py)，只查 `after < shipment_id <= ceiling`。两个数都要保存。页满按最后**检查过**的单号前进，哪怕整页都被跳过。触顶、短页或空页即结束，下一轮重新从头取上限。这个上限只限制扫描范围，各页没有共享数据快照。
3. 查到的版本只是候选。[prepare](check.py) 在独立短事务内按主键执行 `FOR UPDATE SKIP LOCKED`。没取到行可能是正忙，也可能已不存在，返回 `DEFERRED`，不发、不确认完成。拿到行后仍按状态、版本和 `s:{发货号}:r:{版本}` 核对，查询原意图时不能跳锁。改址先提交就只允许当前版本，回滚则仍看旧地址。普通提醒仍走原来的等待式锁定读。
4. 仅 `FIRST_INTENT` 表示本地首次保存意图。重复操作只读回，`STALE` 不使用旧地址，`KEY_CONFLICT` 或 `RECONCILE_FIRST` 交给对账。对 `UNKNOWN` 只查原引用。扫到最后一页、甚至一次没抢到单，都不能作为消息 ACK 或承运商接单证明。

在示例目录中导入时，把同级的 `mysql-commission-settlement` 目录加入 Python 模块路径，以复用其中的事务工具。每次调度调用一次，存储位置和告警由调用方负责。

```python
from bounded_sweep import Cursor, sweep_page

cursor = None if saved_pair is None else Cursor(*saved_pair)
outcomes, following = sweep_page(worker, page_size=50, cursor=cursor)
# 核对 outcomes 后再保存 following。None 表示下次从头开始。
```

如果分页中途异常，丢弃失效连接，按原位置退避重试。此前各单可能已分别提交，不能据此重发。位置丢失可从头补扫，已有意图还要独立跟踪发送结果。监控最老待发时长、连续跳过和整轮耗时，长期锁住的单需排查持锁事务。跳锁只针对该行，意图唯一键、其他记录、元数据锁和网络仍可能等待。此读法不适合要求一致快照的报表或基于语句的复制。

### 在本机复现

从仓库根运行。需要 Python 3.9+、pip、本机 Docker Unix socket 和下列已存在的 MySQL 官方镜像。脚本不拉取镜像，镜像检查失败时先核对本地依赖。临时实例只映射随机回环端口，数据放在 tmpfs，使用容器生成的 CA 验证 TLS。脚本按唯一名称和标签移除自己的容器。

```sh
(
  set -eu
  docker image inspect mysql@sha256:2eefa37102820b382a2655dd5f0d3c237dc9e7101881cf8606f0552b134676ac --format '{{.Id}}'
  driver=$(mktemp -d)
  trap 'rm -rf -- "$driver"' EXIT
  python3 -m pip install --no-cache-dir --only-binary=:all: --no-deps --target "$driver" \
    -r labs/mysql-commission-settlement/requirements.txt
  PYTHONPATH="$driver" python3 -B labs/mysql-shipment-address-snapshot/verify_docker.py
)
```

[运行入口](verify_docker.py)先回归默认地址隔离、双方争锁和[漏提醒补扫](verify_sweep.py)，再执行[业务断言与核对 SQL](verify_bounded.py)。**2026-12-22** 在 macOS 26.5 arm64、Docker Desktop 27.3.1、Linux arm64 容器、MySQL 8.4.13 InnoDB、REPEATABLE READ、Python 3.13.7、PyMySQL 1.1.2 实测。退出码应为 0，输出节选如下。

```text
CONTROL moving tail: cursor 100 -> 103, late 99 still queued; fresh pass recovered 99
CONTROL blocking sweep: 1205 on 201, no intent for 202
PASS busy: 201 deferred, 202/A committed, cursor=(202,203)
PASS wrap: stopped at 203 despite 204; next pass 201/B/v2 before 205, UNKNOWN readback only
PASS rollback: full page deferred at ceiling; next pass 301/A/v1, C absent
PASS competition: 402 claimed once, replay ends at empty range, 403 waits for fresh pass
PASS final: 14 intents, 201/B/v2 and 301/A/v1 verified, queue empty
PASS separate invalid fixture: zero ID stops a fresh pass
```

仅在测试连接把行锁等待设为 1 秒来复现 1205。改址事务真实持锁期间，第二个连接跳过 201 并提交 202。下一轮 201 只绑定 B/v2，旧 A 提醒拒绝。另一笔改成 C 的事务回滚，301 仍绑定 A/v1。另验另一连接先接手 402，重复旧页不能越界领取 403。两个临时对照副本分别关闭跳锁和取消查询上界，前者再次遇到 1205，后者在 402 已处理后错误扫到 403，均被断言检出。

这里用合成地址代号，直接调用提醒消费函数，未重跑 Broker。未运行长期调度、生产鉴权、多机切换或承运商接口，不能承诺固定秒数内一定发出。原 Linux 脚本的 MySQL 8.0.46 记录保留原日期。

官方参考：[锁定读与队列跳锁](https://dev.mysql.com/doc/refman/8.4/en/innodb-locking-reads.html) · [普通读的可见性](https://dev.mysql.com/doc/refman/8.4/en/innodb-consistent-read.html) · [行锁等待参数](https://dev.mysql.com/doc/refman/8.4/en/innodb-parameters.html#sysvar_innodb_lock_wait_timeout) · [MySQL 8.4.13 并发用例](https://github.com/mysql/mysql-server/blob/mysql-8.4.13/mysql-test/suite/innodb/t/skip_locked_nowait.test)。
