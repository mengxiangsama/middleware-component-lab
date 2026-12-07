# Redis 回执落盘门槛：副本已读到，不等于副本 AOF 已同步到磁盘

**解决什么问题？** 服务写入订单回执后，打算要求主节点和至少一个副本确认 AOF 同步，再向调用方返回“达到落盘门槛”。`SET` 的 OK 或 `WAIT 1 ...` 都不能单独证明这个承诺。即使副本已经读到回执，在没开 AOF 时也不会给出副本落盘确认。

**怎么使用？** Redis 7.2+，在实际配置允许且业务确实需要时，在**同一条**连接上先写入，再在事务外执行有界的 `WAITAOF 1 1 timeout_ms`。分别检查主和副本计数，只有两个条件都达到才给出相应确认；低于门槛时把结果标为未确认，不能把它当成写失败或未写入。应用应以业务回执 ID 核对结果并做幂等重试，而不是无条件再执行有副作用的操作。

```text
SET lab:receipt:order-42 rev-1
WAIT 1 2800
WAITAOF 1 1 2800
```

这里的 `WAIT` 用于对照，不是生产中执行 `WAITAOF` 的前置步骤。不要用三个各自新建连接的 CLI 进程照抄。也不要用无限等待的 0；在 `MULTI` 内命令不阻塞等待。副本 fsync 确认可提升收到确认时的持久性证据，但不是强一致或故障切换的绝对保证。先核对部署是否支持此命令和 AOF，再按业务延迟预算选门槛。

## 最小实测

Linux x86_64、C 工具链/GNU make、curl、Python 3；脚本会从官网下载固定 Redis 7.4.12 源码并核对 SHA-256，只编译所需二进制。依次运行两台回环副本，每次只保留一主一副，AOF 文件都在独立临时目录。

```sh
sh labs/redis-receipt-aof-quorum/verify.sh
```

- 副本未开 AOF：`WAIT=1`，双方都能读到 `rev-1`，但 `WAITAOF=[1,0]`，门槛未满足。
- 换成开启 AOF 的临时副本：从 `rev-1` 更新到 `rev-2`，`WAIT=1` 且 `WAITAOF=[1,1]`，主副都读到新修订。
- 只核对这两组 ACK、读值和门槛判断；没有真实回执、宕机重启、故障切换或云 Redis 联调。

[Redis WAITAOF](https://redis.io/docs/latest/commands/waitaof/) · [Redis WAIT](https://redis.io/docs/latest/commands/wait/) · [Redis 上游 AOF 测试](https://github.com/redis/redis/blob/7.4/tests/integration/aof.tcl)
