# MySQL + Redis：商品下架后，乱序库存消息不能把它改回可售

**解决什么业务问题？** SKU 101 先从 7 件改成 5 件，再下架。下架消息先到，库存消息后到。消息直接写 Redis 会让下架商品重新显示成可售；删缓存后，迟到消息也不能把键重新建起来。

**建议怎么使用？** MySQL 同一事务保存 SKU 状态、库存、递增版本和完整待发事件。Redis 只做展示：热键原子比较版本，冷键只读 MySQL 主库回填；回填必须持有当前加载标识，并且不低于这次加载期间收到的事件版本。下单仍走 MySQL 的可售状态与库存事务。

## 接入步骤

依赖 MySQL 8.0 InnoDB、Redis 与可执行 SQL/EVAL 的客户端。运行例程用 Python 3.12、PyMySQL 1.1.2 和 redis-py 5.2.1。Java 项目可在商品查询和消费者中用现有 JDBC/MyBatis 与 Redis 客户端接入；本轮未验 Java 客户端。

1. **后台变更库存或上下架**：按 [SQL 表结构](schema.sql) 更新 `sku_id / revision / listed / available`，版本加一，在同一事务插入以 `(sku_id, revision)` 唯一的待发快照。下架保留状态行，不用同一 SKU ID 重建后让版本归零。消费者只收已提交的完整快照，不能把「库存加一」当作整个状态。
2. **消息消费者**：向 [Lua 脚本](stock_view.lua)传一个键 `stock:view:<sku>`、模式 `event`、版本、状态和数量。版本用十进制字符串传输并按长度、字典序比较，避免 Lua 数值精度使相邻大整数混同。热键只更新到更高版本；同版同内容判重，同版异内容拒绝并告警。真正冷键返回 `COLD`，不创建键；若回填已在途，则只提高该回填的版本下限（`FENCED`）。
3. **商品查询**：调用 `begin`，命中则展示（下架不展示数量）。未命中先取得加载标识，再到 MySQL 主库读取最新已提交快照，然后 `fill` 原子核对标识和版本下限。若返回 `STALE` 或 `TOKEN_LOST`，不能直接展示刚读的 SQL 快照：重新读并有限重试，本例最多尝试三次。加载标识过期为 30 秒，完成后的热键在样例里不过期。实际项目需按容量选择过期策略、监控事件延迟并设计补查。

后台写入 → MySQL 状态 + 待发快照 → 消费者 → Redis 原子比较；商品页 → Redis 命中，或从主库回填 → 展示。结算查询权威库存，不用这些展示数据决定是否扣减。

## 运行并核对

Linux x86_64、非 root、Python 3/pip、curl、dpkg-deb、tar、C 编译器和 GNU Make。脚本校验 MySQL 与 Redis 固定发行包，启动两个隔离回环实例；MySQL TCP/TLS，Redis 为仅供实验的回环 TCP。无需 Docker 或线上账号。

```sh
sh labs/mysql-redis-stock-view/verify.sh
```

| 用例 | 结果 |
| --- | --- |
| 下架事件先到，库存 5 件的旧消息后到 | 保持下架；准确区分相邻版本 `9007199254740992` 与 `9007199254740993`；同版重投忽略、异内容拒绝 |
| 删除展示键，先重放旧消息 | Redis 不被重建；从 MySQL 回填后仍下架、不展示数量 |
| 回填查到下架，但写前收到重新上架 2 件的新版 | 拒绝旧回填，旧消息不会调低版本下限；重读主库后展示 2 件 |
| 在途键被删，下一条查询已重建 | 旧标识无效，不能改掉新下架结果；另一事务尝试上架 9 件后回滚，待发记录对独立连接不可见 |

2026-12-09，托管 Debian 13 x86_64，CPython 3.12.16 / MySQL 8.0.46 / Redis 7.4.12。数据库与缓存真实运行；[验证脚本](verify.py)从已提交的 MySQL 待发记录取值，按指定顺序投递，未接真实 Broker 或商城。用 DEL 模拟键消失，未触发真实内存淘汰或定时过期。未验证消息漏发补查、Redis 主从、读副本、性能和生产缓存过期策略。**已知新版到达后防倒退，不保证新事件尚未到时页面已更新。**

官方资料：[Redis Lua 原子执行](https://redis.io/docs/latest/develop/programmability/eval-intro/) · [Redis 7.4.12 EVAL 上游测试](https://github.com/redis/redis/blob/7.4.12/tests/unit/scripting.tcl) · [MySQL InnoDB 锁](https://dev.mysql.com/doc/refman/8.0/en/innodb-locking.html)。
