# Redis 回执落盘门槛：副本已读到，不等于副本 AOF 已同步到磁盘

**解决什么问题？** 服务写入订单回执后，打算要求主节点和至少一个副本确认 AOF 同步，再向调用方返回“达到落盘门槛”。`SET` 的 OK 或 `WAIT 1 ...` 都不能单独证明这个承诺。即使副本已经读到回执，在没开 AOF 时也不会给出副本落盘确认。

**怎么使用？** Redis 7.2+，在实际配置允许且业务确实需要时，在**同一条**连接上先写入，再在事务外执行有界的 `WAITAOF 1 1 timeout_ms`。分别检查主和副本计数，只有两个条件都达到才给出相应确认；低于门槛时把结果标为未确认，不能把它当成写失败或未写入。应用应以业务回执 ID 核对结果并做幂等重试，而不是无条件再执行有副作用的操作。

```text
SET lab:receipt:order-42 rev-1
WAIT 1 2800
WAITAOF 1 1 2800
```

上面的 SET 只作协议对照，不能直接用作幂等写入。业务入口见[同号重试](#receipt-retry)。这里的 `WAIT` 用于对照，不是生产中执行 `WAITAOF` 的前置步骤。不要用三个各自新建连接的 CLI 进程照抄。也不要用无限等待的 0；在 `MULTI` 内命令不阻塞等待。副本 fsync 确认可提升收到确认时的持久性证据，但不是强一致或故障切换的绝对保证。先核对部署是否支持此命令和 AOF，再按业务延迟预算选门槛。

## 最小实测

Linux x86_64、C 工具链/GNU make、curl、Python 3；脚本会从官网下载固定 Redis 7.4.12 源码并核对 SHA-256，只编译所需二进制。依次运行两台回环副本，每次只保留一主一副，AOF 文件都在独立临时目录。

```sh
sh labs/redis-receipt-aof-quorum/verify.sh
```

- 副本未开 AOF：`WAIT=1`，双方都能读到 `rev-1`，但 `WAITAOF=[1,0]`，门槛未满足。
- 换成开启 AOF 的临时副本：从 `rev-1` 更新到 `rev-2`，`WAIT=1` 且 `WAITAOF=[1,1]`，主副都读到新修订。
- 只核对这两组 ACK、读值和门槛判断；没有真实回执、宕机重启、故障切换或云 Redis 联调。

[Redis WAITAOF](https://redis.io/docs/latest/commands/waitaof/) · [Redis WAIT](https://redis.io/docs/latest/commands/wait/) · [Redis 上游 AOF 测试](https://github.com/redis/redis/blob/7.4/tests/integration/aof.tcl)

<a id="receipt-retry"></a>

## 主副确认不足，重连后如何核对同一张回执？

**解决什么业务问题？** 订单 42 的受理结果是 `accepted:shipment-7`。副本能读到，但主副落盘计数只有 1、0。重试不能覆盖成另一票，也不能再发货。先看[订单回执方案选择](../../docs/scenarios/order-receipt-durability.md)。

**建议怎么使用？** 本例只存已确定的业务结果副本。每个订单只对应一份不可变回执。上游负责身份、权限和字节规范化。多商户或可变版本需另行划分键空间。使用独立 Redis 主节点和一个副本，主副均开启 AOF，实验使用 `appendfsync always`。生产需评估写入延迟和保留成本。

1. 在订单库提交之后调用 [confirm 和 decision](receipt.py)。初次传 `retry=False`。Lua 在一个主节点串行检查并写入，已有不同值直接拒绝。相同内容重新 SET 并保留已有期限，让新连接有自己的写入位置。重复确认会产生写流量，不承载业务扣减。新键默认不过期。
2. 使用非事务流水线把脚本和 WAITAOF 发往同一连接，禁用客户端自动重试。仅在实际写过且本地为 1、副本至少为 1 时判为 confirmed。脚本返回冲突或缺失时即使第二条命令返回计数也忽略，转 review。
3. 计数不足返回 unconfirmed。断连或超时异常同样按未知处理，先查权威记录，限次退避后使用原字节与 `retry=True`。查不到不自动新建。不得根据此结果撤销原业务或重新下单。脚本仅连本机，以下为已准备好主节点后的调用示例。

```python
from receipt import confirm, decision

reply = confirm(port, "42", b"accepted:shipment-7", retry=True)
status = decision(reply)
```

### 本机验收

在隔离 Python 3 环境、仓库根运行。需要 C 工具链、GNU Make、curl、tar、sha256sum 或 shasum，勿开启 Python 优化。脚本校验并编译 Redis，使用回环随机端口和独立数据目录，退出回收。无需预先启动 Redis。

```sh
python3 -m pip install --no-cache-dir redis==6.4.0
sh labs/redis-receipt-aof-quorum/verify.sh --recovery
```

2026-12-24，macOS 26.5 arm64、CPython 3.13.7、Redis 7.4.12、redis-py 6.4.0。[重试和重启断言](verify_restart.py)先接无 AOF 的副本，再更换为启用 AOF 的副本，最后停止两端并按原目录单独重启主节点。每次调用新建连接。冲突请求不能改结果，重试不存在的 43 号也没有增加键，主副键数均为 1。

```text
PASS created (1, 0), replica readable, not confirmed
PASS replayed (1, 1), conflict and missing blocked, keys=1
PASS primary restarted: accepted:shipment-7, no replica (1, 0)
```

[原 WAIT 对照](verify.py)同步复跑，两组均返回 1，只有开启副本 AOF 后才得到双确认。使用合成订单回执，未接订单库。仅验证正常停止后的主节点恢复，未验断电、集群选主、主从切换或过期回收。

官方参考　[协议](https://redis.io/docs/latest/commands/waitaof/) · [写入](https://redis.io/docs/latest/commands/set/) · [源码](https://raw.githubusercontent.com/redis/redis/7.4.12/src/replication.c) · [示例](https://raw.githubusercontent.com/redis/redis/7.4.12/tests/unit/wait.tcl) · [事务外流水线](https://raw.githubusercontent.com/redis/redis-py/v6.4.0/redis/client.py)
