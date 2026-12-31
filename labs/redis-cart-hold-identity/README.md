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

<a id="watch-scope"></a>

## 同一个购物车改不同 SKU，为什么 WATCH 也会冲突？

**解决什么问题？** A 设备准备把 SKU A 从 1 件改成 2 件，B 设备只把 SKU B 改成 3 件。若整个购物车是同一个 Redis Hash，WATCH 观察的是键，不是字段。B 写了别的字段，A 的事务也会取消，热点购物车可能反复冲突。

**怎么使用？** 已经使用一个 Hash 时，可以沿用[按字段核对预留的 Lua](#edit-revision)。若允许每个 SKU 独立一个带 TTL 的键，例如 `cart:9:A`，可用 [WATCH + SET XX KEEPTTL](watch_edit.py)。先核对原预留 ID 和编辑版本，再用 `MULTI/EXEC` 只写该 SKU；独立的 B 键更新不打断 A。相同 SKU 更新仍互斥，重试不能自动换新版本。例程的值是 `预留号|件数|版本`，初始化必须原子设置正的绝对期限或 TTL。

1. Python 3 安装 `redis==5.2.1`。接入购物车展示编辑入口时调用 `apply(client, key, (hold_id, seen_revision), qty)`。同预留合法更新保留原截止；丢失、无期限、换预留或旧版本不写。
2. 同一 SKU 冲突，重新读，按原意图处理。连接中断时写入结果可能未知，即便客户端报告 WATCH 失败也不要认定肯定没写；需要知道原操作是否受理时用权威回执。本例是展示改量，不作为扣库存或下单凭证。
3. 多 SKU 要一起生效时不能拆成几个独立的成功回执；根据需要选同键脚本或 MySQL 事务。每 SKU 一个键也会产生更多键，列表读取与回收需单独设计和测试。

在仓库根运行，准备 Redis 7.4.2 或 7.4.12 与 Python 3.10+：

```sh
python3 -B labs/redis-cart-hold-identity/verify_watch.py /path/to/redis-server
```

[真实 Redis 回环验证](verify_watch.py)：同 Hash B 改成 3 导致 A 未写；拆键两次都生效，A=2、B=3，A 的绝对期限不变。同一 SKU 仍拒绝冲突；强制原预留到期并创建新预留后，旧写入和重放都不能改新值和期限。实测 Debian 13 Linux x86_64、Redis 7.4.12、redis-py 5.2.1，未覆盖集群、主从或网络中断。

参考 [Redis 事务与 WATCH](https://redis.io/docs/latest/develop/using-commands/transactions/) · [SET](https://redis.io/docs/latest/commands/set/) · [官方事务测试](https://raw.githubusercontent.com/redis/redis/7.4.2/tests/unit/multi.tcl)。

<a id="revision-limit"></a>
## 怎样防止错误版本改掉首版数量或越过上限？

在[限时购物车](../../docs/scenarios/cart-hold-quantity.md#revision-limit)展示改量入口，先保留 JSON 原始类型。修复前用预留 R 的布尔版本 True 把 1 件改为 9 件，实际读回 R|9|2。现在 [apply](watch_edit.py) 要求传二元组，版本严格为 int，范围 1 至 2147483647，与 [Hash 脚本](update_hold.lua)的数字范围一致。Redis 客户端需开启 decode_responses=True。

输入不合法先纠正，存量格式异常应告警核查，均会抛 ValueError。上限是本例业务约定。VERSION_LIMIT 时停止重试，不给原编号重置版本或续时，需要继续预留时由权威服务重新检查并发放新编号。旧请求继续使用旧编号，不能自动替换为新编号重试。

2026-12-26，macOS 26.5 arm64，Python 3.13.7、redis-py 5.2.1，官方 Redis 7.4.2 源包用 Apple clang 21 编译。按上方命令给 [verify_watch.py](verify_watch.py) 传入该版本的 redis-server，两次回环实测一致。独立键拒绝六种错误版本和六种坏记录。独立键与 Hash 都从上限前一版改到 2 件，再改 9 件被拒，读回值和原绝对期限一致。

```text
Redis 7.4.2 redis-py 5.2.1
PASS rejected 6 invalid revisions and 6 malformed records without changing value or expiry
PASS WATCH and Lua: UPDATED then VERSION_LIMIT, R|2|2147483647, same deadline
PASS WATCH hash: editing B aborted pending A even though field A never changed
PASS per-SKU WATCH: B and A both committed; A deadline unchanged
PASS same SKU conflicts and stale replays rejected; replacing a hold kept its new quantity/deadline
```

未验证版本到顶后的真实审批或主从切换。本次没有重跑 7.4.12。[SET 参数](https://raw.githubusercontent.com/redis/redis/7.4.2/src/commands/set.json) · [版本定义](https://raw.githubusercontent.com/redis/redis/7.4.2/src/version.h)

<a id="watch-unknown"></a>
## 购物车改量断线后，能告诉用户“修改冲突，没改成功”吗？

不能仅凭 WatchError 下结论。redis-py 5.2.1 在连接中断和 EXEC 因被监视键变化而取消时都可能抛出该异常。旧版把两种断线都报成 CONFLICT，包括已从 1 件改成 5 件的情况。

独立 SKU 键的改量接口调用 [apply](watch_edit.py)。仅将该客户端版本的空 EXEC 返回对应的 `Watched variable changed.` 判为 CONFLICT。连接、超时及未识别的 WatchError 返回 UNKNOWN。异常文案依赖版本，升级时重跑下面的对照。不要用客户端的无条件重试包装整个改量流程。

- UNKNOWN 时从权威节点重读，允许重试时只有限次提交原预留 ID、原版本、原目标数量。已变版或换号则停止，展示当前值，交用户确认。当前值相同也不能证明哪个请求生效。
- CONFLICT 时本次事务取消，重新加载后再决定是否发起新操作。要证明原操作是否成功，需要与写入一同持久化的请求回执。

2026-12-30，macOS 26.5 arm64、Python 3.13.7、Redis 7.4.2、redis-py 5.2.1。在隔离 Python 环境准备依赖，把 REDIS_SERVER 指向本地 7.4.2 可执行文件，仓库根运行：

```sh
python3 -m pip install redis==5.2.1
python3 -B labs/redis-cart-hold-identity/verify_watch.py "$REDIS_SERVER"
```

[回环测试](verify_watch.py)两次结果一致：

```text
before: UNKNOWN, observed R|1|1, replay UPDATED, deadline unchanged
after: UNKNOWN, observed R|5|2, replay STALE, deadline unchanged
race: CONFLICT, observed R|7|2, replay STALE, deadline unchanged
```

测试客户端在发送事务前，或另一连接确认提交后且本端读取回包前，主动断开套接字并注入连接异常。竞争组由另一客户端先改到 7 件。Redis 执行、读回和绝对期限核对均为实测，未模拟公网丢包、主从切换或库存扣减。参见 [Redis 事务](https://redis.io/docs/latest/develop/using-commands/transactions/) 与 [redis-py 5.2.1 实现](https://github.com/redis/redis-py/blob/v5.2.1/redis/client.py)。

<a id="remove-hold"></a>
## 旧页面移除商品时，怎样保护另一台设备的新操作？

**解决什么业务问题？** 直接 HDEL 会删掉当前商品，即使另一端已改量或重加。只比预留 ID 会漏掉改量，只比版本会漏掉重加后又从第一版开始的情况。

**建议怎么使用？** 对带字段期限、值为 ID|数量|版本 的购物意向 Hash，在删除接口按已认证用户确定购物车键。新预留 ID 不得复用，同一预留每次改量必须推进版本。正常改量用 [update_hold.lua](update_hold.lua)，移除单独调用 [remove_hold.lua](remove_hold.lua)，不把数量零解释成删除。

~~~python
from pathlib import Path
remove = client.register_script(Path("labs/redis-cart-hold-identity/remove_hold.lua").read_text())
result = remove(keys=[basket], args=[sku, seen_hold_id, seen_revision])
~~~

版本必须先验证为正整数，拒绝布尔值。脚本在 Redis 内核对字段内容和截止时间再 HDEL。REMOVED 表示删除成功，MISSING 只说明已不存在，不能证明谁删除。超时后读取当前状态，必要时原参数重试。遇到 VERSION_CONFLICT 或 STALE 时停止，不能自动换新版本重删。INVALID 检查请求，BAD_VALUE 或 NO_DEADLINE 保留原记录供排查。删除最后一个字段会连同空 Hash 消失。

在独立 Python 环境准备 [Redis 7.4.2](https://github.com/redis/redis/tree/7.4.2) 的 redis-server，从仓库根运行。脚本自动启动回环随机端口实例并清理。

~~~sh
python3 -m pip install redis==5.2.1
python3 -B labs/redis-cart-hold-identity/verify_watch.py /path/to/redis-server
~~~

2026-12-31，macOS 26.5 arm64、CPython 3.13.7、Redis 7.4.2、redis-py 5.2.1，两轮[实测](verify_watch.py)末两行相同。

~~~text
remove: edit wins -> VERSION_CONFLICT, retry -> MISSING, re-add -> STALE
12 remove/edit races: one winner each, sibling value and deadline unchanged
~~~

先分别固定两种提交顺序。改量先到保留 5 件和原期限，移除先到则改量不能复活。重加为 NEW|1|1，旧 R 的第一版删除被拒。再用两条连接并发执行，每轮 12 次，逐次核对胜者和字段状态，最后确认 B 仍为 9 件且绝对截止不变。另测无期限、坏值和畸形版本。未验删除回执、主从切换或库存解冻。参考 [HDEL](https://redis.io/docs/latest/commands/hdel/) 与 [字段绝对期限](https://redis.io/docs/latest/commands/hpexpiretime/)。
