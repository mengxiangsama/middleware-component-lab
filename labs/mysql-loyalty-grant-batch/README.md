# MySQL 手工补发：写了余额，也要写对流水

**解决什么问题？** 资格不足时 `INSERT ... SELECT` 正常执行但不写行。余额若只按会员更新，就算包在同一事务里，仍可出现多发 500 却没有流水。

**怎么用？** 从已确认的补发资格逐条入账，事务开始后用四列业务键锁住资格。取出一次的会员和积分同时供流水和余额使用。余额用行内累加；两处均写成才提交。既有流水返回原结果，不允许按变化的请求金额覆盖或再发。

1. **依赖与隔离**：[表结构](schema.sql)使用 InnoDB、非空复合唯一键和外键；测试依赖 Linux x86_64 非 root、Python 3.12、pip、curl、dpkg-deb。运行脚本只在临时回环 MySQL 测试库初始化；不读取业务凭据。
2. **接入位置**：资格生产与审批是在发放前的独立步骤，将服务端确认的会员、规则、来源及积分写入已发布批次。冻结批次后再预览。 [例程](verify_grant.py)内的 `PREVIEW` 列出 READY、NO_WALLET、POSTED、CONFLICT。空资格不进入预览；指定没有资格的会员时入口返回 INELIGIBLE。正式接入需限制发布批次可被改写的权限，设计审批、重新审批和纠错，不应允许客户端通过换批次号绕过旧资格。
3. **事务**：在管理服务的一次库内事务中，按完整键 `SELECT ... FOR UPDATE`；需要与预览一致时比较原预期金额。流水已有同额则不改余额；变更值列为冲突。无流水，才插入流水、按资格会员累加该积分；钱包不存在时回滚。相同资格的执行方走相同锁顺序。预览不锁定未来的执行：应用仍需重新检查和记录每条结果。
4. **恢复和核对**：连接断开等结果不明时，向主库按原业务键查流水，核对记录身份和金额，不换号；无法确认时保留待核对。本例实测写入异常后按原键重试，不曾注入提交回包丢失。过去的余额异常只能从原始记账证据对账；没有完整证据不能推导出应加或应扣多少。

```sh
sh labs/mysql-loyalty-grant-batch/verify.sh
```

从独立连接按键查 `points_ledger`，同一实验开始余额已知，用 `wallet.points - 起始余额` 对比该会员流水和；生产钱包还有其他写入，不能把总余额直接与单批流水相减。

| 验证 | 观察结果 |
| --- | --- |
| 旧逻辑在一事务内 | 资格写入 0 行仍给会员加 500，余额从 1,000 到 1,500；`100+14=99+15=114` 的编号冲突报 1062 |
| 正常流程 | 无资格不发，缺钱包不留流水；同一资格并发等待后返回原结果，改 1 积分也报冲突。两条不同规则的有效流水为 500 和 200，余额 1,000→1,700 |
| 中途出错 | 流水已插但更新钱包前异常；回滚后该会员无流水、余额仍 1,000。原键重新提交后为 1,300；预览不再把这笔当待发 |

2026-12-14，OpenAI 托管 Debian 13 / x86_64、CPython 3.12.16、PyMySQL 1.1.2、MySQL Community 8.0.46 InnoDB／回环 TLS。资格是合成的、初始批次在实验开始时已固定；不验证批次生成、真实管理端审批、旧账修复、不同分库、线上钱包或大批处理。参考 [MySQL INSERT … SELECT](https://dev.mysql.com/doc/refman/8.0/en/insert-select.html)、[锁定读](https://dev.mysql.com/doc/refman/8.0/en/innodb-locking-reads.html) 和 [InnoDB 错误处理](https://dev.mysql.com/doc/refman/8.0/en/innodb-error-handling.html)。

<a id="approved-revision"></a>

## 补发资格换版：待发会被拦，已发仍查原流水

[业务接入](../../docs/scenarios/loyalty-grant-reconciliation.md#approved-revision)。2026-12-17，OpenAI 托管 Debian 13 x86_64，MySQL 8.0.46/InnoDB、Python 3.12.16、PyMySQL 1.1.2。运行 `sh labs/mysql-loyalty-grant-batch/verify.sh --revision`。脚本用真实连接 ID 在 `performance_schema.data_lock_waits` 核对两个提交顺序都在批次主键等待，再看余额和流水：

| 顺序与重试 | 预期结果 |
| --- | --- |
| v2 先换版，旧 v1 的 500 分紧接着执行 | v1 被拦、余额仍 1,000；移出的资格不发。新 v2 450 分入账前故障全部回滚，原号重跑后余额 1,450、一条流水 |
| v1 的 200 分先写，v2 切换等待 | 余额最终 1,200、一条 v1 流水；v1 重试原样返回，v2 请求 700 分进入待核对 |

[MySQL 8.0 锁定读](https://dev.mysql.com/doc/refman/8.0/en/innodb-locking-reads.html) · [锁等待表](https://dev.mysql.com/doc/refman/8.0/en/performance-schema-data-lock-waits-table.html)。示例把审批快照视为真的、不可变且已落库；没有实现 RBAC、发布记录审计或撤销历史积分。
