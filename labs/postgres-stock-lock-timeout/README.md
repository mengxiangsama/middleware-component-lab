# PostgreSQL：扣减库存等锁超时后，先回滚再重试整笔

**解决什么问题**：库存行被另一笔事务占住，当前线程不能无限等。就算应用捕获了锁超时异常，也不能在已经失败的事务里继续写“扣减成功”流水。

**怎么使用**：在库存事务开始时设置 `SET LOCAL lock_timeout` 给等锁设限，按 SQLSTATE 判断具体失败，回滚后在新事务中重新做库存条件更新和流水。示例需要 Linux x86_64 非 root、Shell、curl、tar、xz、unzip、SHA1 校验工具及 Python 3/pip。脚本在临时目录下载 PostgreSQL 17.8 发行包及 Psycopg，只启动回环测试服务，退出时清理：

```bash
sh labs/postgres-stock-lock-timeout/verify.sh
```

## 在哪里接入

1. 在写库存的同一个事务内设置 `SET LOCAL lock_timeout = '120ms'`。例子用短时间便于核对；线上值要参考可用请求时间、冲突频率和持锁操作。如果也设 `statement_timeout`，注意它限制语句，不只管等待锁。锁等待预算设得更长时，可能先收到语句超时。不要通过全局配置给无关业务施加同样限制。
2. 库存 SQL 应检查余额（例如 `WHERE sku = ? AND units >= ?`），确认成功才写业务流水。余额不足、锁冲突、请求取消是不同结果。连接池归还连接前要确保事务已经清理。
3. Java/JDBC 可用 `SQLException.getSQLState()`；在 Spring 的事务方法内不要吞掉 SQL 异常后继续提交。若业务允许重试，从原事务外启动一笔新事务，重读或使用有条件的更新，并用稳定的业务操作 ID 去重。不要将 57014 当成“肯定没执行、可以直接重放”。

## 核对库存和流水

| 观察 | 实测结果 |
| --- | --- |
| 第一连接先从 10 扣 3，但暂不提交；第二连接更新同一 SKU | 先得到 `55P03`（锁不可用），下一条语句得到 `25P02`（事务已失败）。 |
| 第二连接回滚，第一连接随后提交 | 等锁失败事务中的预写流水被撤销；库存先可见 10，第一连接提交后为 7。 |
| 单独执行一个超过语句预算的语句 | 得到 `57014`（查询被取消），再回滚。 |
| 第一连接已经提交，第二连接在新事务重做 | 提交前第三连接看见 7，提交后看见库存 5 和一条流水。 |

示例用三个真实 PostgreSQL 连接、合成库存和 Psycopg 客户端，未验证 JDBC 驱动或连接池、死锁、网络中断、生产负载。语句超时及事务失败解释见 [PostgreSQL 17 连接选项](https://www.postgresql.org/docs/17/runtime-config-client.html)、[SQLSTATE 表](https://www.postgresql.org/docs/17/errcodes-appendix.html) 和 [ROLLBACK](https://www.postgresql.org/docs/17/sql-rollback.html)。
