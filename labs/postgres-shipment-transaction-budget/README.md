# PostgreSQL 17 transaction_timeout：限制整笔过账，不只是单条 SQL

## 这个组件在项目中解决什么问题

发货批次过账分多条 SQL。每条都在 1 秒内，不代表整笔事务也能在服务给定的预算内完成。如果只限单句，超过整笔预算的事务仍可能提交。需要核对的是事务是否结束、连接是否还可用、批次是否真正变为已过账。

## 怎么使用

1. PostgreSQL 17 引入 `transaction_timeout`。在单个事务或专用会话按业务设置适当预算，例如 `SET LOCAL transaction_timeout='1100ms'`；`statement_timeout` 仍针对每条语句。配置值按真实查询时间和连接池预算选，不全局照抄实验值。更短的超时先起作用；官方文档列出了与 statement/idle 超时的优先级。
2. 先把本批发货状态与相关数据库更新放入同一事务。事务超时会结束会话而不只是取消语句；客户端遇到 `25P04` 应丢弃该连接并按业务 ID 在新连接核对结果。这不撤回已做的外部请求或消息，也不是遇任意连接错误就立即重做业务的理由。
3. [本例](verify.py)用真实独立 PostgreSQL 和两条受控 pg_sleep 构造一个总预算超限的事务。Linux x86_64 / 非 root，需 Python、pip、curl、unzip、tar；脚本的 JAR 和数据都只留在临时目录。

```sh
sh labs/postgres-shipment-transaction-budget/verify.sh
```

Debian 13 x86_64 / PostgreSQL 17.8 / psycopg 3.3.2 实跑：仅设单句 1 秒时两条 650ms 均成功，整笔过账提交；同时设 1100ms 事务预算后第二步收到 `25P04`、连接已关闭。新读连接查到对照批次已过账，受限批次仍未过账。仅验证单节点合成事务，不测试连接池恢复、真实业务吞吐或外部副作用。

[PostgreSQL 客户端默认设置](https://www.postgresql.org/docs/17/runtime-config-client.html) · [SQLSTATE](https://www.postgresql.org/docs/17/errcodes-appendix.html) · [上游事务处理](https://github.com/postgres/postgres/blob/REL_17_STABLE/src/backend/tcop/postgres.c)
