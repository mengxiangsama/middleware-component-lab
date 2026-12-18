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
4. 只读结果不是发奖凭证。下游以持久的原活动期次与会员资格防重。大结果不要用不受控的脚本全量扫描；批处理或数据库关联更适合大名单。名单人数不变却换人，需要独立明细校验或摘要，计数检查挡不住。

## 运行和实测

准备 Redis 7.4.12 的 `redis-server`、`redis-cli` 与 Python 3；从仓库根运行。脚本启动回环实例，不连接已有 Redis。

```sh
python3 -B labs/redis-award-eligibility-intersection/verify.py /path/to/redis-server /path/to/redis-cli
```

Debian 13.7 x86_64、CPython 3.12.16、Redis 7.4.12：

- 默认 SUM 得 A=101、B=100，两人入围；权重 1/0 后 A=100、B=99，只 A 入围。C 原始 105 未变且不入围。
- 未封板、混用旧版和新版、已封的非空资格键丢失均拒绝；同版已封且明确零资格返回空候选。
- 只实测单节点的候选计算，未验证真实资格上游、发布并发、集群、性能或发奖。

参考：[ZINTER 和权重](https://redis.io/docs/latest/commands/zinter/) · [EVAL_RO](https://redis.io/docs/latest/commands/eval_ro/) · [Redis 7.4.12 官方有序集合测试](https://github.com/redis/redis/blob/7.4.12/tests/unit/type/zset.tcl)。
