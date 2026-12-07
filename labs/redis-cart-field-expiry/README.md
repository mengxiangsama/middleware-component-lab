# Redis Hash：修改限时购物车条目时怎样保留原过期时间？

**解决什么问题？** 普通条目和限时预留可以存在同一个 Redis Hash 中。若限时条目已设置字段 TTL，客户端用 `HSET` 保存绝对数量，会把该字段原有过期时间清掉。这个临时预留就可能长期留在购物车。

**怎么使用？** Redis 8.0+ 可用 `HSETEX ... FXX KEEPTTL`，只给存在的字段写绝对值并保留原过期时间。创建时直接用 `HSETEX ... FNX PX` 同时写值和到期条件。已经到期后，`FXX` 更新返回 0，不重新创建。对只允许增减数量且确认条目还有效的路径，单个 `HINCRBY` 能保留已有的字段期限，但对不存在字段会创建它，必须另外处理存在性、幂等和数量边界。

## 业务场景和接入

购物车服务将普通 SKU 写为无字段 TTL，活动 SKU 的预留设置独立截止。读取数量用于预览，不能替代真正的库存预留、归还和下单核验。

```redis
HSET cart:7 regular 1
HSETEX cart:7 FNX PX 60000 FIELDS 1 promo:000042 1
HSETEX cart:7 FXX KEEPTTL FIELDS 1 promo:000042 2
HPEXPIRETIME cart:7 FIELDS 2 promo:000042 regular
```

- `HPEXPIRETIME` 返回字段绝对时间（毫秒）、`-1`（无截止）或 `-2`（字段不存在），别用整个 Hash 的 `PTTL` 代替。
- 只有在写入返回成功后，绝对值才更新；`FXX` 仅能证明字段存在，不能证明它已设置 TTL。之前的错误写入已把期限清掉时，`KEEPTTL` 不会补救。应由应用校验重建策略。
- Redis 7.4 有字段过期指令但没有 `HSETEX`。低版本需要另行实测原子组合与缺失规则，不能把先读 TTL 再独立写两步当成无竞态。

## 如何实测

需 Linux、make、C 编译器、curl、tar、Python 3。脚本下载并构建 Redis 8.4.9，绑定回环随机端口、禁用持久化，使用本轮 CLI，不访问共享 Redis。

```sh
bash labs/redis-cart-field-expiry/verify.sh
```

| 操作 | 结果 |
| --- | --- |
| 写入 3 个限时字段，分别用 `HSET`、`HSETEX ... FXX KEEPTTL`、`HINCRBY` 改数量 | 都变为 2，只有 `HSET` 把字段期限改成 -1；其余绝对时间原样保留 |
| 等期限经过后重查 | 只清除保留期限的两个字段；普通字段仍在，错误覆盖的临时字段也仍在 |
| 对已过期字段再发 `FXX KEEPTTL` | 返回 0，原字段不重建 |

只验证单节点字段 TTL。没有测试故障转移、跨机时钟、库存补偿或客户端重试。参考 [Redis HSETEX](https://redis.io/docs/latest/commands/hsetex/)、[HEXPIRE](https://redis.io/docs/latest/commands/hexpire/) 和 [HPEXPIRETIME](https://redis.io/docs/latest/commands/hpexpiretime/)。
