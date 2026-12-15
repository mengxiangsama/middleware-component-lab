# Redis 购物车预留的迟到修改和多端竞争

**解决什么问题？** SKU 000042 的购物车库存预留 R1 到期。用户随后重新预留 1 件，生成 R2。网络里迟到的 R1「改为 3 件」即使保留 TTL，如果只检查 SKU 字段存在，也会覆盖 R2。预期旧请求不能改数量或延长期限，新请求仍能修改 R2。

**怎么用？** 如果同一 Hash 字段仍以 SKU 为键，把不可重复的预留 ID 和数量写在同一个值里，并让修改请求携带此前发放的预留 ID。用服务端 Lua 在一次执行中比较 ID、读原绝对期限、修改数量、恢复同一字段的期限。优先考虑更简单的建模：能以预留 ID 做独立键时，不必复用 SKU 字段；同一预留内还要防乱序时，使用下方[编辑版本校验](#edit-revision)。先按[购物车业务场景](../../docs/scenarios/cart-hold-quantity.md)判断是否已经进入报价和下单阶段。

## 最小接入

1. 创建预留时生成从未复用的业务 ID。示例值为 `R2|1`，同一字段用 `HPEXPIRE` 设置期满时间；创建操作也应在业务侧确保值和期限一并生效。修改接口传 `cartKey, sku, expectedHoldId, quantity`。
2. 使用 [update_hold.lua](update_hold.lua)。它校验请求和现值，先比 ID 并取得 `HPEXPIRETIME`；期限正常时用 `HSET` 写值，再用 `HPEXPIREAT` 恢复原毫秒时间。示例兼容 Redis 7.4 的字段 TTL，不依赖 Redis 8 的 HSETEX。
3. `UPDATED` 才是成功；`MISSING` 和 `STALE` 让调用者重新读取当前预留，不用旧请求偷偷重建。无期限或坏数据应告警。缺少恢复期限的命令权限时先返回 `DENIED`；Lua 的原子执行不是运行时错误后的自动回滚，生产调用侧要处理错误并核对实际状态，不能据此直接认定扣减成功。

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

<a id="edit-revision"></a>
## 同一次预留内，重试把 3 件改回 2 件怎么办？

**保留原截止，再加编辑版本。** 仅比较 ID 时，`L1` 内的「改 2 → 改 3 → 重发改 2」三次都合法。多端会同时修改时，让服务端在接受每次编辑时增加版本，即使数量后来改回原值也不复用版本。只在本次预留有效期间比较版本，换预留还要比较 ID。

### 修改接口

在[原脚本](update_hold.lua)的参数末尾增加期望版本。使用一把购物车键，SKU 和预留 ID 是 1 至 64 位字母、数字、下划线或短横线。新数量为 1 至 1000 的十进制整数。版本从 1 开始，不带前导零，样例上限为 2147483647。用户身份和购买资格由业务端先核对。

以下是已有隔离实例中字段 `sku-000042` 为 `R2|1|1` 且具有正的剩余有效期时的调用形式。在仓库根设置 `CLI` 为该实例的 redis-cli 路径、`PORT` 为它的端口。自动化验证见下方脚本，脚本结束时实例已关闭。

```sh
"$CLI" -h 127.0.0.1 -p "$PORT" HPEXPIRETIME lab:cart:edits FIELDS 1 sku-000042
"$CLI" -h 127.0.0.1 -p "$PORT" --eval labs/redis-cart-hold-identity/update_hold.lua lab:cart:edits , sku-000042 R2 3 1
"$CLI" -h 127.0.0.1 -p "$PORT" HGET lab:cart:edits sku-000042
"$CLI" -h 127.0.0.1 -p "$PORT" HPEXPIRETIME lab:cart:edits FIELDS 1 sku-000042
```

无其他写入时，首次应得到 `UPDATED`、`R2|3|2`，前后两个毫秒截止相等。原样重发返回 `VERSION_CONFLICT`，数量和截止不变。三参数旧协议只编辑两段值，新协议只编辑三段值。升级时可先让所有读写端识别两种格式，再对新预留启用版本，旧预留按原期限退出。未验证在线迁移。

| 返回或现象 | 应用处理 |
| --- | --- |
| `UPDATED` | 本次编辑已接受，版本加一。刷新展示，不能据此确认库存已扣。 |
| `VERSION_CONFLICT` 或结果未知 | 重读当前值。若业务允许重试，保持同一 ID、版本和原意图，限制次数。冲突时交给用户确认，不把期望版本自动换成最新值。需要证明某次操作是否成功时，另需可靠回执。 |
| `MISSING` / `STALE` | 字段缺失或已换预留。结束旧操作，不在编辑接口重建。 |
| `FORMAT_MISMATCH` / `VERSION_LIMIT` | 禁止混用格式或版本回绕，刷新协议或交给业务重新核定预留，不能自行续时。 |
| `INVALID` / `BAD_VALUE` / `NO_DEADLINE` | 分别检查参数、存量格式和预留期限。缺期限时不猜测一个新有效期。 |
| `DENIED` / `EXPIRY_ERROR` 或脚本报错 | 写前检查部分权限，读命令无权限也可能直接报错。原子执行不会回滚已经成功的命令。核对值与字段截止，不确定时暂停编辑并对照权威记录修复。 |

### 运行与结果

2026-12-15 在 macOS 26.5 ARM64、Python 3.13.7 用 Redis 7.4.2 服务端和 CLI 实测。仓库根运行[构建及验证脚本](verify-macos.sh)。需要可用的 C 编译工具、make、curl、tar 和 shasum。脚本核对[官方源码摘要](https://github.com/redis/redis-hashes/blob/master/README)，在临时目录从 `src` 构建两个目标，结束时清理。也可以用上方的二进制命令复跑。

```sh
sh labs/redis-cart-hold-identity/verify-macos.sh
```

[verify.py](verify.py)用两个线程同时放行两个独立客户端，核对任一方获胜时的值、版本和截止。另用一个回环连接发送真实 EVAL，主动不取响应，通过不同连接确认写入后再重试。以下为新增输出，最后仍需看到单独一行 `PASS`。

```text
PASS identity only: 2 -> 3 -> late 2 overwrites 3, original deadline intact
PASS concurrent edits: one UPDATED, one VERSION_CONFLICT, winner at revision 2
PASS back to quantity 1: revision 3 rejects revision 1, original deadline intact
PASS unread reply: observed 5 at revision 4, replay cannot undo 6 at revision 5
PASS format: no implicit upgrade or downgrade, malformed and exhausted revisions rejected
PASS expiry: no resurrection, new hold at revision 1 rejects old ID, regular item untouched
```

原两段值实验于 2026-12-07 在 Debian 13 x86_64、Python 3.12.16 和 Redis 7.4.2 上运行，本次在 Mac 复跑。测试的初始字段和期限分步写入，仅作无竞争的测试准备。未联调原子创建、真实客户端网络故障、库存服务或 Redis 主从切换。参考 [7.4.2 字段到期测试](https://github.com/redis/redis/blob/7.4.2/tests/unit/type/hash-field-expire.tcl)与 [Lua API](https://redis.io/docs/latest/develop/programmability/lua-api/)。
