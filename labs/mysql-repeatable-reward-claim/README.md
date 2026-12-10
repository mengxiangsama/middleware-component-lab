# MySQL 循环领奖：重试与下一次点击是两件事

**解决什么？** 累计达标多轮时，点一次只领一轮；丢了回复不能把同一次点击算成下一轮。**怎么用？** 固定点击目标和标识，锁进度后先读取原回执，再用同一事务提交该轮全部发放、进度和回执。适用前提与其他方案见[循环任务领奖](../../docs/scenarios/repeatable-reward-claim.md)。

## 事务顺序

[DDL](schema.sql) 定义三张 InnoDB 表：`progress` 主键是会员和任务实例，`grant_ledger` 每轮每类奖励唯一，`claim_receipt` 每个会员和任务实例内的操作 ID 唯一。本例第 `n` 轮门槛为 `n×10`，奖励为测试徽章 1 与积分 5；发放明细就是合成账本，不调用外部服务。

请求示例：`{"taskRunId":900,"expectedRound":1,"requestId":"click-7a"}`。服务鉴权后使用会员主键，先校验请求字段格式、实例归属和访问权限；示例只提供事务入口，没有 HTTP 鉴权层。

1. 以 READ COMMITTED 开始事务，按点查主键 `SELECT accrued,next_round ... FOR UPDATE`。相关写入口须对同一个会员和任务实例采用同一锁序。积累进度走同一行；本例只测领奖事务。
2. 查 `claim_receipt`：命中按保存的目标轮核对。同轮回原结果；不同轮拒绝复用键。这里先查原回执，因为成功后当前轮已经变化；如果先验当前轮，合法的成功重试也会被报成过期。
3. 未命中时，拒绝旧轮、超前轮和未达标请求。插入两项奖励，推进 `next_round`（不扣累计值），写成功回执，最后提交后返回。示例拒绝不记回执；生产若还有其他会改变业务含义的参数，要一并绑定原请求或内容摘要。
4. 在 Java 实现时用同一个 JDBC 连接或同一个 Spring 事务，确保异常向事务边界传播并整笔回滚。不能在两项发放之间调用外部服务；独立的库不受这里的回滚保护。

实际事务和用例见 [verify_claim.py](verify_claim.py)。重放回执是当时结果，查询接口才代表最新进度。

## 运行

在非 root 的 Linux x86_64 上准备 Python 3、pip、curl、sha256sum、dpkg-deb。默认复用 [MySQL 准备脚本](../mysql-commission-settlement/mysql-env.sh)下载并校验 8.0.46 和 libaio，PyMySQL 固定 1.1.2；也能通过 `LAB_MYSQL_ROOT`、`LAB_LIBAIO_DIR`、`LAB_PYMYSQL_DIR` 使用对应已解包的依赖。仅启动临时回环实例，不读取业务配置。

```sh
sh labs/mysql-repeatable-reward-claim/verify.sh
```

## 实测结果

2026-12-10，托管云 Linux x86_64（Debian 13），MySQL Community 8.0.46、PyMySQL 1.1.2、CPython 3.12.16；示例启动真实 InnoDB 回环实例，通过 SQL 核对进度、奖励明细及回执。

| 输入 | 独立连接核对的状态或结果 |
| --- | --- |
| 旧实现：第 1 轮提交后丢弃答复，用同一请求再发 | 已写第 1 和第 2 轮，四条明细、没有回执，累计与门槛为 110/30；唯一键并未冲突 |
| 新实现：同样弃掉第 1 轮答复，按原键原轮重试 | 返回原回执 110/20，仍只有第 1 轮两条明细；原键指定第 2 轮拒绝，另一个新键指定旧轮也拒绝 |
| 第 2 轮写入第一项后异常 | 回滚到第 1 轮已领取状态，第 2 轮无明细、无回执，仍 110/20 |
| 用户主动指定第 2 轮并用一个新键 | 110/30，发放账本四条；此时再重放第 1 轮仍回历史 110/20，当前进度不退回 |
| 两个不同的键并发抢同一轮；另一个未达标请求 | `performance_schema.data_lock_waits` 观察到真实等待；一个成功一个旧轮拒绝，9/10 没有写发放明细或回执 |

“丢答复”由测试代码在提交后故意丢弃返回值，不是网络故障注入。未验证 HTTP、Java/JDBC、外部真实发奖、任务周期切换、规则热改、生产迁移或负载。

官方资料：[InnoDB 锁定读](https://dev.mysql.com/doc/refman/8.0/en/innodb-locking-reads.html) · [MySQL 提交与回滚](https://dev.mysql.com/doc/refman/8.0/en/commit.html)
