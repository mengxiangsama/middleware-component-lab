# Redis 购物车预留：拒绝上一轮预留的迟到修改

**解决什么问题？** SKU 000042 的购物车库存预留 R1 到期。用户随后重新预留 1 件，生成 R2。网络里迟到的 R1「改为 3 件」即使保留 TTL，如果只检查 SKU 字段存在，也会覆盖 R2。预期旧请求不能改数量或延长期限，新请求仍能修改 R2。

**怎么用？** 如果同一 Hash 字段仍以 SKU 为键，把不可重复的预留 ID 和数量写在同一个值里，并让修改请求携带此前发放的预留 ID。用服务端 Lua 在一次执行中比较 ID、读原绝对期限、修改数量、恢复同一字段的期限。优先考虑更简单的建模：能以预留 ID 做独立键时，不必复用 SKU 字段；同一预留内还要防乱序时，另带单调版本或动作 ID。

## 最小接入

1. 创建预留时生成从未复用的业务 ID。示例值为 `R2|1`，同一字段用 `HPEXPIRE` 设置期满时间；创建操作也应在业务侧确保值和期限一并生效。修改接口传 `cartKey, sku, expectedHoldId, quantity`。
2. 使用 [update_hold.lua](update_hold.lua)。它校验请求和现值，先比 ID 并取得 `HPEXPIRETIME`；期限正常时用 `HSET` 写值，再用 `HPEXPIREAT` 恢复原毫秒时间。示例兼容 Redis 7.4 的字段 TTL，不依赖 Redis 8 的 HSETEX。
3. `UPDATED` 才是成功；`MISSING` 和 `STALE` 让调用者重新读取当前预留，不用旧请求偷偷重建。无期限或坏数据应告警。权限不全先返回 `DENIED`；Lua 的原子执行不是运行时错误后的自动回滚，生产调用侧要处理错误并核对实际状态，不能据此直接认定扣减成功。

## 运行和核对

准备 Redis 7.4.2 的本地服务端及客户端二进制和 Python 3.9+，不需要 Docker。以下脚本只启动本轮自有的环回测试实例，核验 PID，退出后停止实例并删除测试目录。不要把这份历史测试版本直接作为生产部署版本建议。

```sh
python3 -B labs/redis-cart-hold-identity/verify.py \
  --server /absolute/path/to/redis-server --cli /absolute/path/to/redis-cli
```

| 情形 | 业务结果 |
| --- | --- |
| R1 已过期，尚无 R2 | 旧请求返回 MISSING，字段仍不存在 |
| R2 为 1 件，旧逻辑只检查字段存在 | 误写为 R1 的 3 件，绝对期限仍等于 R2 原期限 |
| 身份校验后，连续重试两次 R1 请求 | 两次 STALE，R2 保持 1 件，截止不变 |
| R2 合法改为 2 件 | UPDATED，R2 变为 2 件，绝对毫秒截止保持一致 |
| 无期限、坏数据、数量无效、缺恢复期限命令权限 | 拒绝，值和期限未被覆盖 |

仅实测单机 Redis 和合成购物车，不核对权威库存数据库、支付、集群或故障切换。跨服务库存仍以真实库存服务的版本、持久化和补偿规则为准。

参考 [Redis 7.4.2](https://github.com/redis/redis/releases/tag/7.4.2) · [HPEXPIRETIME](https://redis.io/docs/latest/commands/hpexpiretime/) · [HPEXPIREAT](https://redis.io/docs/latest/commands/hpexpireat/) · [Lua 原子执行](https://redis.io/docs/latest/develop/programmability/eval-intro/)。
