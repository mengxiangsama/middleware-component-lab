# MySQL + Redis：商品下架后，乱序库存消息不能把它改回可售

**解决什么业务问题？** SKU 101 先从 7 件改成 5 件，再下架。下架消息先到，库存消息后到。消息直接写 Redis 会让下架商品重新显示成可售；删缓存后，迟到消息也不能把键重新建起来。

**建议怎么使用？** MySQL 同一事务保存 SKU 状态、库存、递增版本和完整待发事件。Redis 只做展示：热键原子比较版本，冷键只读 MySQL 主库回填。热键有固定截止，消息再多也不能续期；回填必须持有当前加载标识，并且不低于这次加载期间收到的事件版本。下单仍走 MySQL 的可售状态与库存事务。

## 接入步骤

依赖 MySQL 8.0 InnoDB、Redis 与可执行 SQL/EVAL 的客户端。运行例程用 Python 3.12、PyMySQL 1.1.2 和 redis-py 5.2.1。Java 项目可在商品查询和消费者中用现有 JDBC/MyBatis 与 Redis 客户端接入；本轮未验 Java 客户端。

1. **后台变更库存或上下架**：按 [SQL 表结构](schema.sql) 更新 `sku_id / revision / listed / available`，版本加一，在同一事务插入以 `(sku_id, revision)` 唯一的待发快照。下架保留状态行，不用同一 SKU ID 重建后让版本归零。消费者只收已提交的完整快照，不能把「库存加一」当作整个状态。
2. **消息消费者**：向 [Lua 脚本](stock_view.lua)传一个键 `stock:view:v2:<sku>`、模式 `event`、版本、状态和数量。版本用十进制字符串传输并按长度、字典序比较，避免 Lua 数值精度使相邻大整数混同。热键只更新到更高版本；同版同内容判重，同版异内容拒绝并告警。真正冷键返回 `COLD`，不创建键；若回填已在途，则只提高该回填的版本下限（`FENCED`）。
3. **商品查询**：调用 `begin`，命中则展示（下架不展示数量）。未命中先取得加载标识，再到 MySQL 主库读取最新已提交快照，然后 `fill` 原子核对标识和版本下限。若返回 `STALE` 或 `TOKEN_LOST`，不能直接展示刚读的 SQL 快照：重新读并有限重试，本例最多尝试三次。加载标识过期为 30 秒；成功回填才开启新的热键有效期。详见下方的真实过期用例。

后台写入 → MySQL 状态 + 待发快照 → 消费者 → Redis 原子比较；商品页 → Redis 命中，或从主库回填 → 展示。结算查询权威库存，不用这些展示数据决定是否扣减。

## 运行并核对

非 root，Python 3/pip、curl、tar、C 编译器和 GNU Make。Linux x86_64 需 dpkg-deb 和 sha256sum，macOS arm64 需 shasum。脚本校验 MySQL 与 Redis 固定发行包，启动两个隔离回环实例；MySQL TCP/TLS，Redis 为仅供实验的回环 TCP。无需 Docker 或线上账号。

```sh
sh labs/mysql-redis-stock-view/verify.sh
```

| 用例 | 结果 |
| --- | --- |
| 下架事件先到，库存 5 件的旧消息后到 | 保持下架；准确区分相邻版本 `9007199254740992` 与 `9007199254740993`；同版重投忽略、异内容拒绝 |
| 删除展示键，先重放旧消息 | Redis 不被重建；从 MySQL 回填后仍下架、不展示数量 |
| 回填查到下架，但写前收到重新上架 2 件的新版 | 拒绝旧回填，旧消息不会调低版本下限；重读主库后展示 2 件 |
| 在途键被删，下一条查询已重建 | 旧标识无效，不能改掉新下架结果；另一事务尝试上架 9 件后回滚，待发记录对独立连接不可见 |

2026-12-09，托管 Debian 13 x86_64，CPython 3.12.16 / MySQL 8.0.46 / Redis 7.4.12。数据库与缓存真实运行；[验证脚本](verify.py)从已提交的 MySQL 待发记录取值，按指定顺序投递，未接真实 Broker 或商城。用 DEL 模拟键消失，未触发真实内存淘汰或定时过期。这组历史用例未验证消息漏发补查、Redis 主从、读副本、性能和生产缓存过期策略；真实过期局部测试见下。**已知新版到达后防倒退，不保证新事件尚未到时页面已更新。**

官方资料：[Redis Lua 原子执行](https://redis.io/docs/latest/develop/programmability/eval-intro/) · [Redis 7.4.12 EVAL 上游测试](https://github.com/redis/redis/blob/7.4.12/tests/unit/scripting.tcl) · [MySQL InnoDB 锁](https://dev.mysql.com/doc/refman/8.0/en/innodb-locking.html)。

<a id="missed-delist"></a>

## 下架消息没到时，缓存自己过期再查主库

版本比较只会阻止**已见新版**被旧事件盖掉。漏掉最新下架消息时，热键可能仍显示“在售”。把热键有效期和消息解耦：

1. 查主库后第一次成功 `fill`：默认 30 秒；可传第六个参数指定 1–300000 毫秒。本例用 3000 毫秒验证真实过期。脚本核对加载标识及版本下限，通过后消耗标识并设置 `PEXPIRE`。迟到的第二次回填不能重开有效期。
2. 读命中、旧消息、重复消息都不改变 Redis 的绝对过期时刻。比当前缓存更新、却仍早于 MySQL 最新下架的库存消息可以暂时更新热键，但也**不能续期**。过期后，只有主库回填能重新展示；旧消息不建冷键。
3. 升级时让读端、所有事件消费者同时切到新键前缀 `stock:view:v2:`，避免读取旧版本不带 TTL 的持久键；旧键按业务迁移计划处理。本实验不执行现网迁移或批量删除。实际 TTL 要按主库容量与展示允许的误差选；主库不可用时应给出未知/暂不可用，不把旧值当作权威库存。

**2026-12-10 独立实测**，同一命令、托管 Debian 13 x86_64、MySQL 8.0.46 TLS、Redis 7.4.12、CPython 3.12.16、PyMySQL 1.1.2、redis-py 5.2.1。MySQL 提交下架和待发记录，但测试故意不给 Redis 下架消息。仿旧持久键仍显示可售 3 件；新热键收到较新的库存消息、重投及多次命中，`PEXPIRETIME` 均不变。Redis 自己使键失效，不用 DEL；随后旧事件不能重建，下一次读主库确认下架，不展示数量。另验不合法的 TTL 不写入、同加载标识不能再次回填、原有乱序/回滚用例。详见 [验证脚本](verify.py)。

这是一次回环缓存过期恢复，依赖真实主库可读，不是 Broker 漏发补偿或严格的下架延迟承诺。时间从成功回填算，不等于数据库提交时刻；在途读取、主库失败、降级、Redis 主从、真实内存淘汰、并发热点、TTL 容量和生产均未验证。立即不可售时，展示直接查主库；结算始终查权威库存。

官方资料：[Redis EXPIRE 对哈希字段写入的行为](https://redis.io/docs/latest/commands/expire/) · [PEXPIRE](https://redis.io/docs/latest/commands/pexpire/) · [PEXPIRETIME](https://redis.io/docs/latest/commands/pexpiretime/)

<a id="warehouse-vector"></a>
## 多仓总库存：只比较同一仓的版本

**解决什么业务问题？** 同一个 SKU 在两个仓都能发货，两仓各用自己的版本。一个仓刚修改到版本 9007199254740994，另一个仓的更新版本只有 3，不能因为 3 较小就丢，否则总量会少算。

**建议怎么使用？** 版本的命名空间与权威记录对齐：本例是 `(sku, warehouse)`。MySQL 保存每仓的绝对可售数及单调版本，同事务附上完整仓快照。Redis 对已经初始化完整的 SKU，用一个 hash 保存两个仓的版本、数量和总数；[事件脚本](warehouse_event.lua)校验两仓记录和合计后，只比较对应仓的版本，再以「总数 − 该仓旧量 ＋ 该仓新量」一次 HSET 写回。旧版本跳过，相同版本同内容不重复加数，同版不同内容交给对账。

- 输入准备：[建表](warehouse-schema.sql)与[测试入口](verify_warehouse.py)。例程的“总库存”仅对两个固定、都参与该 SKU 展示的仓求和；单一仓的真零仍要保留为明确的仓状态。项目须按可服务仓区定义展示口径，不能将互斥路由或不同市场的库存相加。商品上下架仍是 SKU 级开关，不能被仓级事件改为上架；独立生命周期见前一节。
- 本例预热发生在发事件之前，仅验证**热键增量合并**。键缺失或不完整时，读主库完整仓集合，不用迟到事件只建一个仓的键；真实并发预热需要单独校验每仓版本下界或使用安全的可见版本发布，不能把本例预热序列照搬至线上。异步事件不延长 TTL；下单仍须查权威库存。如果已有整个 SKU 的单一权威事务版本与完整快照，也可使用该全量版本，而非按独立仓版本比较大小。

```sh
sh labs/mysql-redis-stock-view/verify.sh --warehouse-vector
```

2026-12-11，托管 Linux x86_64、CPython 3.12.16、PyMySQL 1.1.2、redis-py 5.2.1；真实 MySQL 8.0.46/InnoDB 回环 TLS 与 Redis 7.4.12 回环。MySQL 事务提交产生 Outbox 数据，脚本读取并故意改变交付顺序。东仓更新先到，总数由 10 变 5；随后西仓版本 3 比东仓版本小，但仍应应用，总数回到正确的 8。迟到的东仓、重放、同版冲突及非法值都不改总量和过期点；西仓归零后总数 2，清掉缓存后旧事件不新建键，直接查库仍为 2。

未验证真实 Broker、并发多仓回填、跨仓调拨的瞬时中间态、区域规则、Redis Cluster 或真实结算。Lua 版本用字符串比较，示例数量是两个无符号 32 位数的和，不代表任意大小或无限仓数。参考：[Redis Lua 脚本执行](https://redis.io/docs/latest/develop/programmability/eval-intro/) · [Redis 7.4.12 源码](https://github.com/redis/redis/tree/7.4.12)。

<a id="warehouse-refill"></a>
### 多仓回填期间又来了新库存，旧快照不能进缓存

承接热键合并。读侧 miss 先用 [Lua](warehouse_event.lua) 登记一次回填标识，再使用一次主库查询取固定仓集合及每仓版本和数量。回填进行中到达的事件只更新对应仓的最低可接受版本，不发布总数，也不延长窗口。每次写回同时校验回填标识和所有仓的版本下限；同版本但数量不同转对账。主库快照如果某一仓没跟上，整个快照都不发布；重查主库并限次重试。重试仍不行应返回无法确认，不能展示被拒的旧快照。

调用顺序见 [回填联调脚本](verify_warehouse_refill.py)：`begin` 返回 `LOAD` 与标识或 `HIT` 与总数；`fill` 只接受两个仓的一致快照；事件仍使用「仓、版本、数量」。重新创建加载键时要用独一标识；旧请求即使回来也无权覆盖新一轮。正常 TTL 只在回填通过后开始；生产可能需要单飞限流，标识在本例只作隔离，不是排他加载锁。

```sh
sh labs/mysql-redis-stock-view/verify.sh --warehouse-refill
```

2026-12-11 托管 Linux x86_64，MySQL 8.0.46/InnoDB 回环 TLS、Redis 7.4.12 回环，CPython 3.12.16、PyMySQL 1.1.2、redis-py 5.2.1。真实库读到东仓更新后的 2 件，但西仓旧 3 件，西仓新 6 件事件已到：合计 5 被拒，重读得到 8 才发布。加载键删除并重建后，旧标识的写回遭拒；新标识下仍须等到西仓归零的版本，最终读到 2。另验缺仓、同版本冲突、回填期间晚旧消息不降低下限、事件不延长等待时间。

只测试固定两仓、主库读、受控交错和手工交付 Outbox 事件。未证明从未送达事件的实时性、跨仓调拨原子可见、缓存节点故障切换、跨服务读一致性或实网负载。如果只接受始终最新的库存或有安全校验要求，应读主库并让交易服务以数据库状态为准。参考：[Redis Lua](https://redis.io/docs/latest/develop/programmability/eval-intro/) · [Redis EXPIRE](https://redis.io/docs/latest/commands/expire/) · [InnoDB 一致性读](https://dev.mysql.com/doc/refman/8.0/en/innodb-consistent-read.html)。

<a id="warehouse-repair"></a>

### 只过期了西仓数量，为什么东仓更新仍然成功？

**解决什么业务问题？** 东仓 7 件、西仓 3 件，总数 10。Redis 里西仓数量字段先于整个键过期，东仓随后改成 2 件。[旧版事件脚本](https://github.com/mengxiangsama/middleware-component-lab/blob/ef2d8e793ce2196aa16aed1b3e01c32d5622eec6/labs/mysql-redis-stock-view/warehouse_event.lua)只核对东仓和总数，仍返回 `APPLIED`。另一次把总数故意改成 19，同样的东仓事件使它变成 14，主库合计只有 5。旧版读入口已能拦住这两种异常，但事件处理方看到的是成功，读者还得等缓存过期或自行回源。

**建议怎么使用？** 能承受主库流量时，异常请求直接查主库最简单。若商品页需要尽快恢复缓存，读和写都先校验两仓，再让一个新加载标识关联一次完整回填。不要在客户端发现异常后直接删键，另一读者可能已经恢复了它。能接受等键自然到期的场景可先绕过缓存，代价是故障期间每次都查库，且没有到期时间的键不会自行恢复。

#### 事件侧和读侧接入

1. 适用于两个固定仓独立更新的展示量。使用[建表语句](warehouse-schema.sql)保存当前量和同事务 Outbox。事件是单仓的绝对数量和单调版本。版本以十进制串在 Lua 内按长度、字典序比较。交易仍经过权威库存校验。若同一笔调拨须原子可见，见[完整调拨快照](../../docs/scenarios/stock-display-out-of-order.md#warehouse-transfer)。
2. 一个 SKU 独占一个有期限的哈希。事件侧用 [warehouse_event.lua](warehouse_event.lua) 校验两仓版本、数量、合计与键的剩余期限，确认没有混入加载字段，之后才区分新版、重放和旧版。`INCOMPLETE` 不改变库存或有效期。保留待处理事件，触发回源后重投，重新核对 `DUPLICATE`、`STALE` 或 `APPLIED`。同版本不同数量返回 `CONFLICT` 时转对账。不能只看 Lua 调用有没有抛异常就确认消费。
3. 商品页调用 [warehouse_reader.py](warehouse_reader.py) 的 `read_total`。用 `decode_responses=True` 的 redis-py 客户端，传入服务端确定的 SKU 和查询函数。查询须使用空闲、自动提交且没有显式事务的主库连接，按 SKU 一条 SQL 取齐两仓，不复用旧快照。下面代码在该实验目录作为模块导入。

```python
from warehouse_reader import primary_rows, read_total

def warehouse_total(cache, db, sku):
    return read_total(cache, sku, lambda item: primary_rows(db, item), attempts=3)
```

4. `begin` 发现异常后，`repair` 在同一段 Lua 中重新检查。已经恢复则返回 `HIT`，有合法加载记录则返回原 `LOAD` 和标识。仍残缺才清除该结构的损坏字段、替换标识，开启 30 秒加载窗口。新建时用全新随机标识。读者共享标识，仍可能同时查库。修复时不从坏键推算丢失的版本，依赖事件已经提交、主库没有回档。
5. **先取得标识，再重新读主库。** 加载期间事件仅记录各仓版本下限和对应数量。两仓都达到要求且标识匹配才能一次发布总数，成功后缓存有效期 30 秒。遇到旧快照、标识失效或加载字段残缺就限次重试。遇到缺仓、冲突或次数耗尽时，调用方处理 `UnconfirmedStock`，展示暂不可确认。数据库和 Redis 连接错误另行处理。不能把未知当成 0，也不要展示写回被拒的快照。

#### 运行与核对

非 root，macOS arm64 使用 Python 3、pip、curl、tar、shasum、C 编译器和 make。脚本校验 MySQL 与 Redis 发行包，构建临时 Redis 并启动独立回环实例。已有预取目录可用 `LAB_MYSQL_MAC_ROOT`、`LAB_REDIS_SERVER`、`LAB_PYMYSQL_DIR`、`LAB_REDISPY_DIR`，分别提供官方解包目录、服务端二进制和两份 Python 包目录。默认不需要 Docker。仓库根执行以下命令。

```sh
sh labs/mysql-redis-stock-view/verify.sh --warehouse-repair
```

[读回断言与竞争步骤](verify_warehouse_repair.py)先对 `west:q` 设置 80 毫秒字段有效期并等待实际消失，确认 `ready`、西仓版本、总数和原键到期点仍在。再分别制造合计错误、对侧版本缺失、键失去到期时间、加载下限缺少数量。读写均拒绝不完整状态。两个独立 Redis 连接同时尝试修复，只得到一个标识。东仓 4、西仓 3 的主库快照尚未回填时西仓归零，7 被拒绝，重读得到 4。迟到修复不重置结果或到期点。连续两次主库读后又提交新版本，读者耗尽两次机会，下一次请求查到 6。另一 SKU 在 MySQL 缺少西仓记录时不可确认，补齐两条零量后返回 0。

2026-12-17，macOS 26.5 arm64、CPython 3.13.7、MySQL 8.0.46 InnoDB 回环 TLS、PyMySQL 1.1.2、Redis 7.4.12、redis-py 5.2.1。完整下载安装和编译一次，另用预取依赖运行三次。以下为四次一致的关键输出。

```text
PASS west field expired or wrong total: INCOMPLETE, no event write or TTL change
PASS two readers share a load; west 3 -> 0 blocks 7, fresh total 4; late repair keeps 4
PASS two stale reads return unavailable; later primary 4 + 2 = 6
PASS lost TTL and torn floor rejected; new load restores 6
PASS SKU 102 missing west: unavailable; both zero: 0; SKU 101 still 6
```

只在固定两仓、单机 MySQL 与 Redis 之间手动投递已提交的 Outbox 行。字段过期用于复现异常，正常写入只对整键设期限。字段齐全、合计自洽的旧数据仍可能陈旧，已完全丢失的记录也无法靠结构校验还原。未验证 Broker 确认、集群切换、真实页面流量、动态仓集合或主库回档。

[Redis HPEXPIRE](https://redis.io/docs/latest/commands/hpexpire/) · [HMGET](https://redis.io/docs/latest/commands/hmget/) · [PTTL](https://redis.io/docs/latest/commands/pttl/) · [Lua 执行语义](https://redis.io/docs/latest/develop/programmability/eval-intro/) · [Redis 7.4.12 字段过期测试](https://github.com/redis/redis/blob/7.4.12/tests/unit/type/hash-field-expire.tcl) · [InnoDB 一致性读](https://dev.mysql.com/doc/refman/8.0/en/innodb-consistent-read.html)

<a id="jetstream-delist-recovery"></a>

## 消息代理停机时刚下架，恢复后怎样补发且不被旧库存覆盖？

**已有 NATS JetStream 和 Redis 时，下架与 Outbox 同事务提交，发布端等真实 PubAck 后才标记已发，消费端按 SKU 版本写 Redis 后再 ACK。** 例如商品库存原为 3，停机时已下架，旧热键还显示 3；Broker 恢复后，保存在 MySQL 的下架事件应让商品停止显示可售，后来重投的旧库存不能把它改回去。若不能接受停机窗口里的旧展示，敏感读取查 MySQL 主库；固定 TTL 回源作为独立兜底，不能代替补投。下单仍按 MySQL 权威状态校验。

1. **商品写入口**：在 InnoDB 同事务更新在售状态、数量、版本和完整 Outbox 快照。按 `(sku_id, revision)` 标识这次状态。版本用十进制字符串传输，避免 JavaScript 或 Lua 把相邻大整数当成同一个版本。
2. **发布 Worker**：从 MySQL 查已提交、尚无成功标记的待发事件，发到已预建的 JetStream Stream/Subject，检查 PubAck（重复确认需核对原文）后才写[发布标记](jetstream-relay.sql)。失败记录应持续可见，按有界退避重试。单 Worker 的[最小代码](verify_jetstream.py)没有多 Worker 租约；多 Worker 的领取、代数确认和确认丢失请看[独立的 JetStream 发货 Outbox 实验](../nats-mysql-shipment-outbox/README.md)，不要只靠 Broker 的短期发布去重窗口。
3. **Redis 消费入口**：持久拉取消费者用逐条 ACK，调用[原 Lua](stock_view.lua)比较完整快照。已更新、已见同样状态、已过时的消息可确认；无热键时不从消息回建，下一请求从主库填；加载中则设置版本下限。遇到同版本不同内容先隔离核对，不能把坏事件当成功。只有权威回填可以重设 TTL。
4. **验收**：分别看 MySQL 待发表、JetStream 序号/重投计数和 Redis 业务字段。Broker 中有消息或发布表有标记都不是页面已经变更。给待发积压、发布时间、重复/冲突和缓存回源各自做监控。

沿用本页 MySQL＋Redis 隔离依赖，另需 JetStream 2.15.3 和 nats-py 2.13.0；脚本按固定校验值准备临时发行包并在回环地址启动。脚本只连接本轮独立测试实例，不连接已有 Broker。

```sh
sh labs/mysql-redis-stock-view/verify.sh --jetstream
```

**2026-12-12 实测**（托管 Debian 13 x86_64 / CPython 3.12.16 / PyMySQL 1.1.2 / MySQL 8.0.46 / Redis 7.4.12、redis-py 5.2.1 / NATS Server 2.15.3、nats-py 2.13.0）：

- Broker 停止且原端口拒绝连接时，MySQL 可以提交下架。回滚的尝试不产生可见事件；真正提交后主库下架/0，Redis 仍在售/3，恰有 1 条未标记待发。
- Broker 用原文件目录重启，发布下架获序号 2 后写入已发标记，待发归零；Redis 变为下架/0。首次应用后故意跳过 ACK，真实第 2 次投递判为同版本重复，状态和原绝对过期时间不变。
- 把已发送的旧库存快照再次发到新序号 3、4：热键拒绝旧更新；删除测试缓存后，旧事件也不能重建键，下一次从 MySQL 回填仍是下架/0。最终无未发记录、无待确认消息。

只联调同一个 MySQL、一个持久 Broker 有序停启、一个不停机 Redis 和单 SKU。没有模拟生产停机时长、发布回执丢失、强杀或掉电、Redis 持久化重启、同库多发布者、集群切换、实际商品页或交易请求；保留独立固定期限测试，并不据此承诺线上陈旧窗口。

参考 [NATS 发布与 PubAck](https://docs.nats.io/learn/jetstream/publishing)、[NATS 确认和重投](https://docs.nats.io/learn/jetstream/acknowledgment)、[Redis EXPIRE 的更新行为](https://redis.io/docs/latest/commands/expire/)及 [PEXPIRETIME](https://redis.io/docs/latest/commands/pexpiretime/)。

<a id="jetstream-lost-puback"></a>

## Broker 已保存下架，发布确认却没收到，重试会怎样？

**解决什么业务问题？** 商品下架已经写 MySQL，JetStream 保存了事件，但发布 Worker 没收到 `PubAck`。另一 Worker 看见待发记录重新发时，不应丢下架，也不能让 Redis 把迟到的在售库存接回去。

**怎么用？** MySQL 的 Outbox 保留原事件和稳定 ID（示例用 SKU 加权威版本）；发布时设置 `Nats-Msg-Id`，校验自己的 `PubAck` 后标记已发，重复确认须[读回原消息并核对](#stock-publish-tcp)。别把 Stream 已保存和 Redis 已处理混成一种 ACK，也不要依赖 Broker 的有限去重窗口解决所有重复。消费者继续按**业务版本及内容**判断：同版同内容是重放，旧版拒绝，同版异内容应核查。Redis 过期和回源仍按原规则执行；不能用消息的 Stream 序号替代业务版本。

```sh
sh labs/mysql-redis-stock-view/verify.sh --jetstream-puback
```

依赖及版本下载同[三组件联调](#jetstream-delist-recovery)。[运行代码](verify_jetstream.py)让独立观察连接收到并故意丢弃本次真实 `PubAck`，发布 Worker 不收到响应。从 Stream 按序号读回完整消息，并确认 MySQL 还待发、Redis 可以先收到且处理下架；新发布连接从 MySQL 读原行再发相同 ID 和内容。

| 复投时间 | 实测结果 |
| --- | --- |
| 3 秒去重窗口内 | JetStream 返回 `duplicate=true` 与原序号，Stream 仍只有一条；收到有效确认才标记发出。 |
| 真正超过窗口 | 相同 ID 获得新序号，Redis 判同版本同内容为 `DUPLICATE`。旧在售库存后来得到更大的 Stream 序号也判 `STALE`；页面仍下架/0，固定有效期未延长。 |
| 完成后核对 | 合成的下架、上架、再下架三条 SQL 事件均只留一条已发记录，真实消费者没有待确认；不拿 Broker 内消息条数当业务状态计数。 |

2026-12-13 北京时间在托管 Debian 13 x86_64、CPython 3.12.16、MySQL 8.0.46 / PyMySQL 1.1.2、NATS Server 2.15.3 / nats-py 2.13.0、Redis 7.4.12 / redis-py 5.2.1 上真实联调。此处丢的是响应交付，不是 TCP 网络故障、集群切换、Broker 副本确认或多 Worker 并发。窗口只用于可控验证，不是生产推荐值。官方参考：[JetStream 发布确认和去重](https://docs.nats.io/learn/jetstream/publishing) · [消息头](https://docs.nats.io/reference/jetstream/api/headers/)。

<a id="rdb-old-stock-recovery"></a>

## Redis 恢复旧 RDB 后，已经下架的商品又显示可售

**解决什么问题？** MySQL 已提交下架，Redis 原来也显示下架。Redis 重启却加载了下架前的 RDB：键还没到期，值和版本一起退回，原来挡旧消息的版本检查不能识别自己回到了旧状态。

**怎么用？** 展示缓存能重建时，优先用空缓存启动并读主库；单纯关闭自动保存不保证既有 RDB 不会被加载。如果旧快照仍会加载，在**受控恢复**里暂停/排空旧读请求（或暂时绕过缓存走主库），在 Redis 外永久保存新的命名空间代号，再让读端和消费者切过去。新代冷键只能从权威主库回填；事件仍按业务版本比较，也不从缺失的键开始创建展示。不能为了让缓存快恢复而绕回旧代。从 Redis 读到的“代号”也可能随 RDB 回退，不拿它当你应该读哪一代的权威记录。

1. **停用旧代读路径**：在恢复前阻断或切走商品页缓存读取，处理在途请求；不能在 Redis 一能 `PING` 就放流量，也不能只靠一次“查代号”解决切换与返回之间的竞争。主库降级需限流；不可确认时显示暂不可用，不报旧可售。下单是否允许一直由主库事务决定。
2. **接入恢复控制**：用 MySQL 的单行 `stock_cache_epoch` 保存代号，恢复动作以事务推进它，且永不往回指。切换时让有效进程获得同一个新代号，并确认旧读者不再服务。示例的 `page` 每次读主库验证本进程代号，这是断言恢复流程，不是吞吐优化方案。旧异步任务一旦绑定物理键，不能在提交时换成新前缀；旧键自然到期，恢复不做全局删除。
3. **核对**：新代首读以前，旧事件在新代返回 `COLD`；首读从 MySQL 看到下架后，旧事件返回 `STALE`。可以看到旧代仍有值，但已退役，不同于任务必须等旧数据完全消失才能恢复。实际 Redis 的绝对过期时刻保留，命中/旧事件没有续期。

运行方式同前（隔离 Linux x86_64，Python 3、curl、make/C 编译工具等，不需 Docker）：

```sh
sh labs/mysql-redis-stock-view/verify.sh --rdb-recovery
```

[可运行验证](verify_rdb_recovery.py)实际保存一份尚显示 **可售 3 件** 的 RDB，随后 MySQL 和 Redis 都推进到下架。仅例程自己的 Redis 执行不保存的新旧切换（`SHUTDOWN NOSAVE`，勿在共享实例执行），再从同一目录启动；新进程的旧键仍为 **可售 3 件**，原绝对过期时刻不变。推进 MySQL 代号后，旧读者被拒，新代首次回源显示下架。旧代在途库存消息虽可将退役键改为 5 件，新代不受影响；之后真实提交重新上架 2 件，新代显示 2。

**验证范围（2026-12-13）**：Debian 13 x86_64、CPython 3.12.16、PyMySQL 1.1.2、redis-py 5.2.1、真实 MySQL 8.0.46 和 Redis 7.4.12。只测单 Redis、受控重启、旧 RDB、代号拒绝与回源；没有自动识别快照回退、在线多节点放量屏障、跨库切主、AOF、Sentinel/Cluster、真实 Broker 或生产读写。业务快照和版本以 MySQL 未回退为前提。参阅 [Redis 持久化](https://redis.io/docs/latest/operate/oss_and_stack/management/persistence/)、[`SHUTDOWN NOSAVE`](https://redis.io/docs/latest/commands/shutdown/) 和 [绝对过期时间](https://redis.io/docs/latest/commands/pexpiretime/)。

<a id="warehouse-transfer"></a>

## 同一次调拨分两条消息，总库存为什么短时变成 6 或 14？

**解决什么问题？** 同一 SKU 在东仓 7、西仓 3，调拨 4 件后是东仓 3、西仓 7。若业务在同一提交点完成两边账务，调拨前后总量都应为 10；即使逐仓消息都通过版本门禁，首条减库存让合计短时为 6，首条加库存让合计短时为 14。

**怎么使用？** 如果两边都由同一个 MySQL 主库管理，明确「一笔调拨一个事务、一版完整展示状态」。原调拨号 + 原参数负责业务去重，同 SKU 根行负责串行；事务内扣入出数量、写收据、递增展示版并在 outbox 保存两仓完整快照。投递器读已提交快照；消费者用同一 Redis key 原子发布两仓和总量，确保读者只看到整版。[表结构](transfer-schema.sql) · [事务与缓存代码](verify_transfer.py)。

1. **调拨入口。** 所有改变该 SKU/仓集合的写路径都须遵守根行锁和版本约定；先核剩余量，再同时写两仓和完整快照。来源与数量相同的原号返回原版，异参拒绝。写失败时库存、收据和 outbox 一起回滚。收据是同库证据，不是 WMS 对方已完成的证明。
2. **Redis 热键。** 示例以一个 Hash 保存版号、东/西数量及总数，`WATCH` 比较旧版，`MULTI/EXEC` 中单次 `HSET` 写完整状态。检测到竞争后重新读版；较旧不覆盖、同版同内容无操作、同版异内容报冲突。版本按精确整数比较（或用保真十进制字符串），不能放进双精度数。多字段必须同一命令读取如 `HMGET`，不能分次拼出新旧两版。
3. **固定 TTL。** 正常事件不续期；空键不由迟到消息创立，要从主库读取完整权威快照。冷键初始化的加载标识和同时收到新事件的协调，另见[已有回填方案](#warehouse-refill)；本例只证明迟到事件遇到空键不建键，不把热键方案当作全量缓存灾备。库存展示不是结算扣减，下单仍以主库为准。
4. **取舍。** 若多仓只独立更新且业务允许短时混合，可以沿用按仓比较版号。若为跨库或真实出库、在途、签收，不能假设发生在同一提交点；应明确在途量、可售口径及补偿/对账，另验聚合发布。单 SKU 根锁的吞吐和大仓集合序列化成本需实测。

```sh
sh labs/mysql-redis-stock-view/verify.sh --warehouse-transfer
```

**2026-12-14 实测**，OpenAI 托管 Debian 13.7 x86_64、CPython 3.12.16、MySQL 8.0.46 InnoDB 回环 TLS / PyMySQL 1.1.2、Redis 7.4.12 / redis-py 5.2.1。真实 MySQL 在只扣东仓时注入故障，另一连接无变化、无收据/outbox；正常提交前独立连接也只见 7/3，提交后快照 3/7。用既有逐仓 Redis 脚本实际观察两个顺序的 6 和 14；整版写只看到合计 10。另一轮西仓调回 1 件，利用两条连接触发真实 WATCH/EXEC 竞争，迟到旧版不能替换相邻的大整数新版 4/6，TTL 不延长。重复、异参、库存不足、空键不重建分别核对。这是隔离真实双组件与直接传递 outbox 行，不是消息代理、实际物流、页面或线上并发压测。

[MySQL 锁定读](https://dev.mysql.com/doc/refman/8.0/en/innodb-locking-reads.html) · [Redis WATCH](https://redis.io/docs/latest/commands/watch/) · [Redis HSET](https://redis.io/docs/latest/commands/hset/) · [Redis 7.4.12 官方 Hash 测试](https://github.com/redis/redis/blob/7.4.12/tests/unit/type/hash.tcl)。

<a id="stock-publish-tcp"></a>
## 下架消息发送时断线，重试收到重复确认就能结案吗？

**解决什么业务问题？** 同一件商品在 MySQL 已下架，展示仍为在售 7 件。发布端断线后重试拿到了原序号。若先前有人用相同 ID 发过另一份库存，直接把下架标成已发会漏掉这次变更。

**建议怎么使用？** 已有 JetStream 且允许展示短暂滞后时，保留同事务 Outbox 和固定 TTL，在发布器校验重复确认。要求实时判断能否购买的请求直接核对权威库存。只需定期刷新展示且可接受更长延迟时，可用本页 MySQL 回源加 Redis 固定 TTL，省去消息通道。仅处理 Broker 重启或窗口外重投，分别参见[停机补投](#jetstream-delist-recovery)和[过窗复投](#jetstream-lost-puback)。

[返回库存展示场景与选型](../../docs/scenarios/stock-display-out-of-order.md#stock-publish-tcp)

### 接入与失败处理

1. 在[库存写入事务](verify.py)锁定 SKU，更新状态并写入全量 Outbox。固定同一个 SKU、版本和序列化格式。这里用 `SKU:revision` 作为消息 ID，正文中的版本用十进制字符串。重试从已提交行取原值。
2. [发布器 send_pending](verify_jetstream.py) 指定预期流，校验确认中的流名和序号。若 `duplicate=true`，使用该序号读取原消息，逐一核对序号、主题、`Nats-Msg-Id` 和完整正文字节。全部匹配后才写[发布标记](jetstream-relay.sql)。这要求有读取原消息的权限和足够长的保留期。格式升级时应保存原始字节或保持可重现的编码，避免语义相同却字节不同。
3. 连接中断先保留待发，重连后按原 ID 和原文有限退避重试。读回异常也不落成功标记。原文已不可查时转人工核账。确认只反映发布，消费者用[版本比较](stock_view.lua)更新 Redis 并独立确认，投递和命中均不延长原过期时间。
4. **同号异内容要暂停普通发布器并保留冲突。** 若错误消息先到，Redis 可能展示错误库存。先让敏感读取查主库，排查消息来源，锁定 SKU 重验当前状态。示例仅在状态仍等于待修复行时递增版本，在事务内再写一条下架事件，单独发出新版本。真实业务已改变时重新核账，不能照抄旧状态。相同版本直接覆盖会失去冲突证据。
5. 修复后原冲突行仍待发。恢复调度前须隔离该行或经审核结案。否则普通循环在窗口内会卡在这条记录，过窗后又可能重新发布它。此例未实现自动隔离。若首次发布时错误事件已经过窗，新的普通确认也无法查出历史撞号，仍需对账。

### 运行与核对

在仓库根目录以非 root 用户运行。macOS arm64 需 Python 3、pip、curl、tar、shasum、C 编译器和 make。脚本复用同仓的 [MySQL 环境](../mysql-commission-settlement/mysql-macos-env.sh)和 [NATS 环境](../nats-mysql-order-timeout/nats-env.sh)，临时准备固定版本、编译 Redis 并启用隔离的回环实例。无需已有数据库或 Docker。

```sh
sh labs/mysql-redis-stock-view/verify.sh --jetstream-tcp
```

[断线和冲突验收代码](verify_disconnect.py)对单次发布建立独立的本地 TCP 连接。第一次截住完整发布帧后断开，Broker 消息数应为零。第二次先从 Broker 收到真实发布确认，关闭连接使发布器收不到响应。此时 Redis 可以先完成下架，重试只补齐 MySQL 发布标记。最后用相同 ID 发入错误在售快照，核对冲突、修复和重放。退出码应为 0，核对下列输出。

```text
PASS TCP before store: pending=1 stream=0, retry seq=1, Redis off/0
PASS TCP after store: Redis off/0 while pending=1, matched duplicate seq=3, pending=0
PASS ID collision: duplicate seq=5, MySQL off/0 pending, Redis on/7 CONFLICT
PASS higher revision: seq=6 Redis off/0, replay STALE, expiry fixed, sent=5 conflict=1
```

序号 5 存的是错误快照。序号 6 修复后，断言逐行核对 MySQL 已发集合、唯一待发冲突、Redis 下架和绝对过期时间、流内 6 条消息以及消费者待取和未确认均为零。修复前的旧发布逻辑在同样的撞号条件下把下架标为已发，流内却只有在售 7 件。

2026-12-16 北京时间，macOS 26.5 arm64、CPython 3.13.7，MySQL 8.0.46 InnoDB / PyMySQL 1.1.2、NATS Server 2.15.3 单节点文件流 / nats-py 2.13.0、Redis 7.4.12 / redis-py 5.2.1。60 秒去重窗口只为测试。覆盖回环 TCP 断开和人工控制的升版修复。未测集群切换、掉电、多发布者竞争、读回权限失败、线上页面或真实交易。

[发布去重](https://docs.nats.io/learn/jetstream/publishing) · [期望流](https://docs.nats.io/reference/jetstream/api/headers/) · [官方示例](https://github.com/nats-io/nats.py/blob/main/examples/docs/learn_jetstream_publishing_dedup.py) · [发布客户端](https://github.com/nats-io/nats.py/blob/v2.13.0/nats/src/nats/js/client.py) · [按序号读取](https://github.com/nats-io/nats.py/blob/v2.13.0/nats/src/nats/js/manager.py) · [服务端去重](https://github.com/nats-io/nats-server/blob/v2.15.3/server/stream.go) · [绝对过期点](https://redis.io/docs/latest/commands/pexpiretime/) · [事务](https://dev.mysql.com/doc/refman/8.0/en/commit.html)

<a id="warehouse-roster-switch"></a>

## 商品更换可售仓，别让旧仓和新仓拼成一个总数

**解决什么问题？** SKU 原由东仓和西仓供货，合计 10。东仓撤下后改由西仓和北仓供货，应该显示 5。若读端缓存按 SKU 覆盖，换仓前读到的 10 可以在换版后晚回填；若改成逐仓累加，缺新仓数量还可能被填成 0。

**建议怎么使用？** 仓集合会变、跨仓必须整版一致时，MySQL 发布完整的「仓清单＋各仓数量」和当前版号，Redis 只缓存指定版号的合计。新请求从主库读一次当前版号，再查该版缓存或回源。旧请求可以完成它读到的旧版，但只回填旧键。真正零库存必须来自完整仓集合；缺任一仓返回未确认，不以旧总数兜底。若每次查库的汇总成本可接受，可先不用 Redis；固定两仓和高频局部更新可以沿用[仓字段修复](#warehouse-repair)，不能拿它直接扩展成动态仓集合。

1. [表结构](warehouse-roster.sql)保留历史版仓清单和数量；[发布代码](roster_view.py)在 InnoDB 中先锁该 SKU 的当前版号，校验预期版，然后写下一版和指针。一批失败全回滚，旧编辑须重新取得本次修改的完整清单。
2. 商品页以读到的主库版号为准，缓存键包含 SKU 和版号；多个销售区域应再带业务范围。读端仅在完整核对后设置有 TTL 的缓存，不再刷新旧键。示例先关注展示，订单下单前仍需按实际可售仓校验和扣减。每次库存变更也须升版，旧版不能原地改。
3. 代号不能在故障恢复后复用；示例不做历史回收。大量更新时旧版保留期须覆盖在途请求与核对窗口，单个 SKU 热写和主库查版成本需实测。当前版号或明细不可证实就拒绝展示确定数字。

从仓库根在独立 Linux x86_64 环境运行，需 Python/pip、curl、tar、make、C 编译器、dpkg-deb 及下载网络：

```sh
sh labs/mysql-redis-stock-view/verify.sh --warehouse-roster
```

**2026-12-17 实测**：OpenAI 托管 Linux x86_64，MySQL 8.0.46、Redis 7.4.12、PyMySQL 1.1.2、redis-py 5.2.1。退出东仓并加入北仓，旧版 10、新版 5，旧快照晚填仍不改新版；失败的完整清单不升版，旧编辑重试被拒。北仓无数量时不缓存或显示 0，两仓明确为 0 才返回 0。[断言](verify_roster.py)仅覆盖单节点、两连接顺序和异常数据，不含真实列表、消息传播、跨机故障与大批量性能。

[MySQL 锁定读](https://dev.mysql.com/doc/refman/8.0/en/innodb-locking-reads.html) · [Redis SET](https://redis.io/docs/latest/commands/set/)。

<a id="warehouse-version-retention"></a>

## 回收旧版与迟到读取、回填的竞争

[接入](../../docs/scenarios/stock-display-out-of-order.md#warehouse-version-retention)。2026-12-17，OpenAI 托管 Debian 13 x86_64，MySQL 8.0.46、Redis 7.4.12、Python 3.12.16、PyMySQL 1.1.2、redis-py 5.2.1。运行 `sh labs/mysql-redis-stock-view/verify.sh --warehouse-retention`。

- 版 1 合计 10，切到版 2 合计 5。故意令旧版 SQL 回收回滚，旧仓行仍在，但 Redis 门禁不退；重试删完旧行。早开始的 RR 读仍能得到 10，却不能回填；新连接查已删旧版为未确认。
- 版 2 的慢请求算出 5 但没写缓存；此时发布版 3 合计 0，回收版 2，再放行旧写入，不会重建旧缓存。补执行版 1 的回收不降低最低版号。
- 精准移除测试 SKU 的最低版号，普通请求不读写缓存，主库复核重建后只允许新版本。旧 RDB 或主从回档测试不在本轮。
- 同一 SKU 的 Lua 键使用同一 hash tag；这里只跑单节点，并不证明集群切换。版本隔离与回收只能用于展示，不能代替真实扣库存事务。

[Redis 官方 Lua 原子语义](https://redis.io/docs/latest/develop/programmability/eval-intro/) · [InnoDB 一致性读](https://dev.mysql.com/doc/refman/8.0/en/innodb-consistent-read.html)。
