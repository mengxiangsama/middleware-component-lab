# PostgreSQL LISTEN/NOTIFY + Java JDBC 发货待办

订单服务把待发货记录写入 PostgreSQL。发货工作者需要在事务提交后尽快开始处理，并且在晚启动或重新连接时找回积压。用 `shipment_queue` 持久化待办，通过 `NOTIFY` 唤醒在线工作者。通知中传待办 ID，工作者按 ID 读取已提交的业务记录。

## 接入步骤

1. 在 Java 项目中加入 `org.postgresql:postgresql:42.7.14`。实验用两条独立 JDBC 连接，一条负责写入，一条负责监听和读取。[Maven 依赖](pom.xml)
2. 在监听连接上执行 `LISTEN shipment_ready` 并提交。连接处于自动提交模式时，语句结束即完成注册。首次启动或重新连接都先完成注册，再查询待办表里的 `PENDING` 记录。启动补扫可能与在线通知读到同一条记录，按待办 ID 处理重复。[LISTEN 的提交和启动顺序](https://www.postgresql.org/docs/17/sql-listen.html)
3. 写入连接关闭自动提交，在同一事务内登记待办，通过 JDBC 参数绑定向 `pg_notify` 传入待办 ID，最后调用 `commit()`。写入出错时回滚整个事务。下面两条语句中的 `?` 都绑定同一个 ID，第一条绑定整数，第二条绑定字符串。[NOTIFY 的事务行为](https://www.postgresql.org/docs/17/sql-notify.html)

   ```sql
   INSERT INTO shipment_queue (id, status) VALUES (?, 'PENDING');
   SELECT pg_notify('shipment_ready', ?);
   ```

4. 用 `connection.unwrap(PGConnection.class).getNotifications(timeoutMillis)` 等待一批通知，传入正毫秒数限定等待时间。逐条读取 `PGNotification.getParameter()` 得到 ID，再从表中读取待办。让监听连接在等待时处于事务之外，并由一个线程使用。[pgJDBC 接收通知](https://jdbc.postgresql.org/documentation/server-prepare/#listen--notify) · [等待行为](https://jdbc.postgresql.org/documentation/publicapi/org/postgresql/PGConnection.html#getNotifications(int))

## 运行与验证

准备 JDK 17，在仓库根目录运行。Maven 下载依赖，[JUnit 示例](src/test/java/io/github/middlewarelab/postgres/ShipmentNotifyTest.java)启动使用临时数据目录和端口的 PostgreSQL 17.12 进程，示例结束后关闭进程。首次运行需要联网下载依赖，数据库进程需以普通用户运行。

```sh
./mvnw -B -ntp -f labs/postgres-listen-notify/pom.xml clean verify
```

| 操作 | 预期结果 |
| --- | --- |
| 写入待办 101，暂缓提交 | 已注册的监听连接收不到 101，也查不到这条记录。 |
| 提交 101 | 原监听连接收到 ID `101`，可查询到 `PENDING`。 |
| 写入待办 102 后回滚 | 收不到 102，也查不到这条记录。 |
| 新连接完成监听注册 | 查表能补到已提交的 101，不会收到过去的 101 通知。 |
| 继续提交待办 103 | 两条监听连接都收到 `103`，新连接可按 ID 查到待办。 |

2026-11-30 在 macOS 26.5 ARM64 和 OpenJDK 17.0.16 上运行。PostgreSQL 17.12 与 pgJDBC 42.7.14 的结果符合上表，且两次 `LISTEN` 均在提交后才完成注册。

此实验覆盖单个 PostgreSQL 实例和独立 JDBC 会话。通知发给所有已注册的会话。多实例领取同一个待办时，还需要在表上实现原子领取和幂等处理。断线期间的待办可以通过查表找回。需要让独立下游按位点消费业务事件时，参考 [PostgreSQL 事务 Outbox + Debezium](../debezium-postgres-outbox/README.md)。

## 官方资料

- [PostgreSQL 17.12 通知实现](https://github.com/postgres/postgres/blob/REL_17_12/src/backend/commands/async.c)
- [pgJDBC 42.7.14 上游通知测试](https://github.com/pgjdbc/pgjdbc/blob/REL42.7.14/pgjdbc/src/test/java/org/postgresql/test/jdbc2/NotifyTest.java)
