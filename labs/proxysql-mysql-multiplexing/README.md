# ProxySQL + MySQL 发货事务连接复用

## 在项目中解决什么问题

发货服务扩成多个实例后，每个实例都维护自己的 JDBC 连接池，空闲连接也会占用 MySQL 的连接额度。把这些实例接到 ProxySQL，由它在各客户端之间复用 MySQL 后端连接。一个事务执行期间使用同一条后端连接，提交或回滚后，符合复用条件的连接可以继续处理其他客户端的请求。[连接复用规则](https://proxysql.com/documentation/multiplexing/)

`Spring Boot / MyBatis → HikariCP → ProxySQL:6033 → MySQL:3306`

- HikariCP 管理每个 Java 实例借还的 JDBC 连接。
- ProxySQL 接收客户端连接，选择 MySQL 后端，并在事务结束后归还可复用的连接。
- MySQL 执行 SQL，按事务隔离规则控制发货状态何时对其他会话可见。

## 怎么使用

1. 在 MySQL 创建业务账号，并授予它更新发货状态所需的表权限。在 ProxySQL 为业务账号配置对应的认证信息和默认主机组。
2. 在 ProxySQL 的管理端口 `6032` 登记 MySQL 后端。下面以名为 `mysql` 的主机和编号为 `10` 的主机组为例。实验将同一条后端配置的连接上限设为 `1`，便于观察事务怎样占用和释放连接。[后端配置](https://proxysql.com/documentation/backend-server-configuration/) · [用户配置](https://proxysql.com/documentation/users-configuration/)

   ```sql
   INSERT INTO mysql_servers (hostgroup_id, hostname, port, max_connections)
   VALUES (10, 'mysql', 3306, 1);
   LOAD MYSQL SERVERS TO RUNTIME;

   INSERT INTO mysql_users (username, password, default_hostgroup)
   VALUES ('order_app', '<业务账号密码>', 10);
   LOAD MYSQL USERS TO RUNTIME;
   ```

   需要配置随 ProxySQL 重启恢复时，执行 `SAVE MYSQL SERVERS TO DISK` 和 `SAVE MYSQL USERS TO DISK`。运行实验时脚本会准备所需的容器、配置和数据。
3. Spring Boot 项目使用 MySQL Connector/J，指向 ProxySQL 的业务端口。MyBatis 通过同一个数据源执行 Mapper SQL，事务边界继续由业务服务管理。[Connector/J JDBC URL](https://dev.mysql.com/doc/connector-j/en/connector-j-reference-jdbc-url-format.html)

   ```yaml
   spring:
     datasource:
       url: jdbc:mysql://proxy:6033/orders
       username: order_app
       password: ${MYSQL_APP_PASSWORD}
   ```

## 怎么运行和验证

需要 macOS 或 Linux、Python 3、Docker 和能拉取镜像的网络。从仓库根目录运行。脚本使用隔离的 Docker 网络启动 MySQL 8.4.13 和 ProxySQL 3.0.13，通过两个 MySQL CLI 客户端执行真实事务。容器不发布端口，退出时移除容器与实验网络。[ProxySQL 发行版](https://github.com/sysown/proxysql/releases/tag/v3.0.13) · [MySQL 官方镜像](https://hub.docker.com/_/mysql)

```sh
python3 labs/proxysql-mysql-multiplexing/verify.py
```

| 操作 | 核对结果 |
| --- | --- |
| A 开启事务，将订单从 `PENDING` 改为 `READY`，保持事务打开 | 记录 A 的 MySQL 后端 `CONNECTION_ID()`，独立观察连接读到 `PENDING`。 |
| B 在 A 提交前发起查询 | 连接池显示 `ConnUsed=1`、`ConnFree=0`，B 处于 `Connect` 且没有分配后端。 |
| A 提交并保持前端连接打开 | B 原来的查询继续执行，读到 `READY`，并返回与 A 事务内相同的 `CONNECTION_ID()`。 |

实验验证 MySQL CLI、ProxySQL 和 MySQL 的连接复用及提交可见性。Spring Boot 配置供接入参考。长事务会延长后端占用时间，临时表、显式表锁和部分会话变量会限制复用。按数据库容量给各主机组分配连接额度，并观察连接池使用情况。[复用限制](https://proxysql.com/documentation/multiplexing/#conditions-where-multiplexing-is-disabled) · [连接与会话统计](https://proxysql.com/documentation/the-admin-schemas/stats/stats-mysql)

2026-12-02 在 macOS 26.5 ARM64、Docker Engine 27.3.1、Python 3.13.7 上实测通过。A 提交前占用后端连接 11，B 等待，独立连接读到 `PENDING`。A 提交后保持在线，B 原来的查询通过连接 11 读到 `READY`。
