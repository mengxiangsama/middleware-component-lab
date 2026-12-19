# Redis：奖品资格名单只筛会员，不给榜单加分

## 这个组件在项目中解决什么问题

活动规定会员同时有资格且原始得分至少 100 才入围。A=100、B=99 有资格；C=105 但没有资格。分数在 ZSET，资格在 Set。直接用 `ZINTER` 做默认 SUM，Set 的成员也会贡献 1 分，导致 B 变 100 被错选。期望只有 A 入围，原分不变。

## 怎么使用

1. 为同一期封榜固定一个不可复用的版本。先由权威来源核对成绩和资格名单，再写入同版本 ZSET 和 Set，并保存独立的预期条数；数据全部准备好才写版本封板。版本一旦发布，就不要再原地修改。示例的三个键共用 `{award-demo}`；集群中的多键调用还需要同槽，这里没跑集群。
2. 已确认两份输入完整且同版时，明确保留成绩的权重，让资格只起过滤作用：

   ```sh
   redis-cli ZINTER 2 '{award-demo}:closed:v7:scores' '{award-demo}:closed:v7:eligible' WEIGHTS 1 0 WITHSCORES
   ```

3. 在候选入口用[只读 Lua](eligible.lua)一次核对锁定版本的三个键名、封板和预期大小，再取交集。无封板或预期有成员但键丢失，返回错误并停止发奖；资格键缺失而权威清单明确应为零人时，才可按空集合处理。随后用原始分判断门槛；若有固定席位，再按[同分政策](../../docs/scenarios/leaderboard-award-cutoff.md)排序和裁决。
4. 只读结果不是发奖凭证。下游以持久的原活动期次与会员资格防重。大结果不要用不受控的脚本全量扫描；批处理或数据库关联更适合大名单。计数挡不住人数相同却换人。需要落库确认时看[双清单核对与席位回执](#filtered-release)。

## 运行和实测

准备 Redis 7.4.12 的 `redis-server`、`redis-cli` 与 Python 3；从仓库根运行。脚本启动回环实例，不连接已有 Redis。

```sh
python3 -B labs/redis-award-eligibility-intersection/verify.py /path/to/redis-server /path/to/redis-cli
```

2026-12-18 在 Debian 13.7 x86_64、CPython 3.12.16、Redis 7.4.12 上实测。

- 默认 SUM 得 A=101、B=100，两人入围；权重 1/0 后 A=100、B=99，只 A 入围。C 原始 105 未变且不入围。
- 未封板、混用旧版和新版、已封的非空资格键丢失均拒绝；同版已封且明确零资格返回空候选。
- 只实测单节点的候选计算，未验证真实资格上游、发布并发、集群、性能或发奖。

参考：[ZINTER 和权重](https://redis.io/docs/latest/commands/zinter/) · [EVAL_RO](https://redis.io/docs/latest/commands/eval_ro/) · [Redis 7.4.12 官方有序集合测试](https://github.com/redis/redis/blob/7.4.12/tests/unit/type/zset.tcl)。

<a id="filtered-release"></a>

## 审批后资格名单人数没变，却换了人，如何确认最终席位？

**解决什么业务问题？** 会员 55 得 150 分却没有资格。9 和 10 都是 100 分，11 只有 99 分。名册把 10 换成 55 时，仍然是 5 份成绩、3 人有资格。仅检查人数会让 55 排在最前。直接从全榜取第一再过滤，还会漏掉合格的 9 和 10。

**建议怎么使用？** 小活动能提供独立封存的成绩明细与资格名册时，先核对全体，再对交集应用门槛和席位规则。复用 SQLite 的唯一回执。只预览且版本确实不可变时可以沿用上面的计数模式。大榜应在有一致快照的存储里批量关联，避免长脚本阻塞 Redis。

### 接入与前提

1. 封榜服务提供同一租户、活动、期次与版本的两份权威输入。独立保留完整原件，不能从待检查的缓存反推。每份至多 100 人，成绩至少一人。会员号为无前导零的正整数文本，最大为 `2^64 - 1`。成绩和门槛为整数，范围是 0 到 `2^53 - 1`。资格可以含没有成绩的会员，只有两边都有的会员参与排序。
2. [keys 和 review](../valkey-warehouse-leaderboard-ties/filtered.py)从规则派生三个键。例如第一期使用 `{award:7:21:1}:closed:v3` 前缀。把成绩写入 `:scores`，资格写入 `:eligible`，最后在 `:sealed` 保存 `scores` 和 `eligible` 两个应到数。发布端要保证同版不复用、不修改。核查失败先停发，隔离错误副本并按原件恢复后重试。
3. [eligible.lua](eligible.lua) 的明细模式传入前缀、两份独立人数、逐条会员与分数、逐个资格会员。在一次 `EVAL_RO` 内核对封板、数量、键名以及每条明细，拒绝重复会员。再按权重 1 和 0 取交集。应用核对交集，先排除低于门槛的会员，再取完整分界组。固定名额按分数降序、同分按数字 ID 降序。并列全收时预算不够就停止。
4. 把包含两份明细、门槛、席位规则和分界组的 `FilteredApproval` 交给可信审批服务保存。以下为调用顺序，[可运行示例](../valkey-warehouse-leaderboard-ties/verify_filtered.py)提供回环客户端、独立输入和全部断言。`cmd` 把 Redis 错误作为异常抛出，交集应返回交替排列的会员号和分数字符串。首次建库只调用一次 `initialize(path)`。

```python
from award import Rule, confirm
from filtered import review

rule = Rule(tenant=7, activity=21, period=1, version=3, expected=5,
            k=1, mode="ties", budget=2)
proposal = review(cmd, rule, 100, scores, eligible)
approved = proposal  # 演示同意这份提案。生产任务应从审批服务取回原批准对象。
release_id, seats = confirm(path, cmd, approved)
```

[confirm](../valkey-warehouse-leaderboard-ties/award.py) 先查本期回执。未提交时通过 `approved.refresh` 复核两份输入，不能换成只查总榜的 `preview`。在 SQLite 写锁内再查一次，表头与席位同事务提交。Redis 读取在写锁之外，复核通过后只写原批准的内容，缓存再被删也不会改变决议。未完成复核且缓存缺件时要先恢复输入。已提交的同一审批即使删榜也能查回，换资格、门槛或改用全榜流程都会被拒绝。

这套流程只确认入围资格。真实审批来源和外部撤销不在实验内。批准后需改名单，应冻结后续发放并按原记录另走复核、冲正，不能换版本重发。同库回执保存完整名单，要按业务要求控制访问和保留期。如果还要发放积分，建库时就用[名册封存、持久审批和 PostgreSQL 续发](../valkey-warehouse-leaderboard-ties/README.md#filtered-wallet)。本节仅有席位回执的库没有审批记录，不能直接用于发分。

### 运行和结果核对

从仓库根运行，需要 Python 3.11 及以上（含 SQLite）、POSIX shell、curl、tar、make 和 C 编译工具。脚本校验 Redis 源包并在临时目录编译，结束后清理。已有 7.4.12 二进制时，可把 server 和 cli 两个绝对路径依次附在命令后。

```sh
sh labs/valkey-warehouse-leaderboard-ties/verify.sh redis
```

2026-12-20 在 macOS 26.5 arm64、Apple clang 21、CPython 3.13.7、Redis 7.4.12 和 SQLite 3.50.4 上实测。查看[测试末尾的查询和断言](../valkey-warehouse-leaderboard-ties/verify_filtered.py)。

| 输入或故障 | 应观察到的状态 |
| --- | --- |
| 10 换成 55，或只换掉未达线的 11 | 原计数模式接受换人后的 55。明细模式两次均拒绝，表头仍为 0 |
| 未入围的 55 减 1 分、12 加 1 分 | 总分、人数和交集均未变，仍拒绝确认。错版、重复会员和超限名册同样被拦截 |
| 第一期，100 分并列第一 | 写首席后抛错，表头和席位均回滚。恢复后两个确认者同时通过复核，最终仅 1 份表头，席位依次为 10 和 9，名次均为 1。删缓存后原请求可查回 |
| 第二期只发一席，第三期明确零资格 | 第二期复核后删缓存仍只选 10。第三期保留空决议。汇总打印 `period / seats / members [(1, 2, 2), (2, 1, 1), (3, 0, 0)]` |

另验资格键意外丢失时不写表头，恢复名册才能重试。两份清单各 100 人时，最大会员号和最大整数分仍准确，前两席选择正确。Valkey 8.1.12 回归原全榜确认及封榜流程。上述过滤后落库只验证 Redis 单节点和同机 SQLite，未验证 Valkey 过滤、集群、外部审批、PostgreSQL 发分或大榜负载。

[Redis ZSCORE](https://redis.io/docs/latest/commands/zscore/) · [SISMEMBER](https://redis.io/docs/latest/commands/sismember/) · [SQLite 写事务](https://www.sqlite.org/lang_transaction.html)
