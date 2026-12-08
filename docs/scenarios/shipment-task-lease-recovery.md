# 发货任务超时重领，避免旧 Worker 覆盖新结果

## 解决什么业务问题？

发货 Worker A 领到任务后超时，Worker B 接手；A 恢复后才报成功。系统若只凭任务 ID 或一次消息 ACK 判断完成，可能让 B 的结果被覆盖，也可能把 B 正在处理的消息提前从待确认列表移走。目标是能补领、只接受当前一轮的数据库回执，并清楚区分消息确认和真实发货。

## 建议怎么使用？

已有 PostgreSQL 任务表时，先用**短事务领取 + 租期和递增代数**。领取时按优先级找候选，使用 `FOR UPDATE SKIP LOCKED` 跳过其他 Worker 正占用的候选。更新并提交租期与代数，再执行外部发货；回写仅接受同任务、同代数、运行中且租期仍有效的条件更新。不以 Worker 曾成功领取作为永久写入资格。

| 方案 | 适用条件与取舍 | 验证范围 |
| --- | --- | --- |
| PostgreSQL 租约和代数（推荐起点） | 业务结果由任务表保存；需要处理超时重领和迟到回执；轮询有负载，也不保证严格公平 | [真实 PostgreSQL 例程](../../labs/postgres-shipment-lease-claim/README.md)，核对跳过行锁、到期重领和条件回写 |
| Redis Streams 接管 + 有归属的 ACK | 已有 Redis Streams 消费组；需要保护当前待确认项，不能凭旧 Worker 的普通 ACK 完成 | [真实 Redis 例程](../../labs/redis-stream-owner-ack-guard/README.md)，检查 owner 和投递次数；不保护业务数据库写入 |
| PostgreSQL 保存业务结果、Redis 负责投递 | Redis 作为唤醒，数据库代数与业务幂等键才是防重复写依据；要设计崩溃在提交后、ACK 前的恢复 | [真实组合联调](../../labs/redis-postgres-shipment-lease/README.md)：接管早于业务租期不提前 ACK；数据库提交后未 ACK 可恢复，不声称外部恰好一次 |

## 接入步骤与失败边界

1. 工作池把 [PostgreSQL 示例里的领取 SQL](../../labs/postgres-shipment-lease-claim/verify.py) 放在领取入口，记录任务 ID、租期及新的代数。真实系统应统一使用数据库时钟。选取的行暂时锁住不是永久跳过；后续领取再查。
2. 写回执时带上自己领取获得的代数。返回零行时重新判断任务是否被接管或过期，不覆盖当前状态；外部承运商请求仍要独立业务幂等，不能依靠数据库回执回滚已经执行的调用。
3. 如由 Redis Streams 接管消息，在当前业务结果已入库后才用 [确认脚本](../../labs/redis-stream-owner-ack-guard/ack.lua) 核对当前 owner 和投递次数再 ACK。普通 XACK 不校验调用方归属。数据库已提交但 ACK 丢失时，由现任消费者核对数据库回执再 ACK，不重新发货。不要将 Redis 投递次数当业务库的全局栅栏；删除或同名复用等情形另做验证。

外部承运商已调用但结果未知时，不依赖本地租约推断对方没下单；按[原引用查单](carrier-create-unknown.md)处理，避免换号重复创建。这一规则与本页租约/ACK 实验是不同验证范围。

## 最小验证

```sh
# Linux x86_64 非 root / Python 3.12，需 pip、curl、unzip、tar
sh labs/postgres-shipment-lease-claim/verify.sh

# Redis 与 PostgreSQL 同任务联调，另需 C 编译器和 make
sh labs/redis-postgres-shipment-lease/verify.sh

# 使用 Redis 7.4.12 的可执行文件，脚本仅启动隔离回环实例
python3 -B labs/redis-stream-owner-ack-guard/verify.py /path/to/redis-server /path/to/redis-cli
```

**2026-12-08 自有云分别复跑：**PostgreSQL 17.8 / psycopg 3.3.2：锁住 000021 时先领 000022；到期前不能重领，到期后代数 1→2；旧代和重复回执 0 行。Redis 7.4.12：旧普通 ACK 清掉待确认项而原消息仍在；带 owner 和次数校验后旧回执为 0，新接手 Worker 的正确 ACK 为 1、重复为 0。同日 [组合实验](../../labs/redis-postgres-shipment-lease/README.md)另验先接管再获租约、回滚后无法确认、提交后不 ACK 的重投恢复。未验证真实发货、故障转移、跨库事务或外部恰好一次。剩余缺口见 [待办](backlog.md)，发布证据见 [维护记录](../maintenance-log.md)。

[PostgreSQL SELECT 行锁](https://www.postgresql.org/docs/17/sql-select.html#SQL-FOR-UPDATE-SHARE) · [Redis XAUTOCLAIM](https://redis.io/docs/latest/commands/xautoclaim/) · [Redis XACK](https://redis.io/docs/latest/commands/xack/)
