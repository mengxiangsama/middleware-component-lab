# Redis Sorted Set：奖励线同分时，前五个元素不一定是前五名

**解决什么问题：** 仓库绩效活动结算时前四名分数不同，第五名有两个 100 分用户 `9` 和 `10`。如果直接取有序集合前五项，Redis 用成员逆字典序把 `9` 放在 `10` 前；这既不是「并列都发」，也未必是「同分按数值 ID 大者优先」。

**怎么用：** 先定业务规则；在不再写入的结榜版本中用 `ZRANGE key 0 4 REV WITHSCORES` 从第 5 项找到最低入围分数，再用 `ZRANGE key +inf 100 BYSCORE REV WITHSCORES` 获取所有不低于该分数的成员（下界默认包含）。样例的 Redis 负责分数索引，业务层决定并列和奖励人数：

1. **并列都发**：按「严格更高分人数 + 1」排名，两个用户都是第 5 名，共六人获奖。
2. **固定五人，同分数值 ID 大者优先**：取回分界分这一整组后再按明确业务次序取足人数。ID 仅当业务定义为无前导零的十进制整数才可按数字解释；字符串 ID 不应用这种规则。样例验证 `10` 占第五席。
3. 榜单为空或不足五人时，不可无条件访问第 5 个元素；先由业务决定有效分门槛和不足名额的处理。结榜版本需在建立后冻结，否则两次查询之间分数变化会产生不一致。真实发奖还需按活动、冻结版本和用户持久化幂等，勿只依赖 Redis 查询。

## 确认名单后要防止重复生成资格

先看[排行榜奖励场景](../../docs/scenarios/leaderboard-award-cutoff.md)。[Redis 与 SQLite 联调](../valkey-warehouse-leaderboard-ties/README.md#award-confirmation)在只读脚本中一次取全分界组，再把已确认的候选和资格一起保存。2026-12-18 在 macOS arm64 另验 Redis 7.4.12、SQLite 3.50.4。两次读之间加分会按旧分界选中 4 人，同刻只读脚本选中 2 人。执行 `sh labs/valkey-warehouse-leaderboard-ties/verify.sh redis` 可复现，含下方原例。未连接真实奖励系统。

## 运行

准备兼容的 `redis-server`、`redis-cli`（实测官方 Redis Open Source 7.4.12）及 Python 3。从仓库根运行：

```sh
python3 -B labs/redis-award-cutoff-ties/verify.py "$(command -v redis-server)" "$(command -v redis-cli)"
```

脚本启动自己的回环实例，关闭持久化、验证服务 PID，断言 Redis 返回固定五席、分界分全员及排名下标，用完关闭；没有接真实 Redis 或发奖系统。实测无门槛以下的 90 分用户；原始五席最后是 `9`，数值次序规则最后是 `10`，并列策略两者都是第 5 名。没有测试集群、构造冻结快照、发奖发送、写入并发或高并列量的性能。大量同分应分页处理冻结快照并评估奖励预算。

官方：[ZRANGE](https://redis.io/docs/latest/commands/zrange/) · [ZREVRANK](https://redis.io/docs/latest/commands/zrevrank/) · [官方有序集合测试](https://github.com/redis/redis/blob/7.4.12/tests/unit/type/zset.tcl)
