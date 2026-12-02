# PgBouncer + PostgreSQL 发货事务连接池

## 在项目中解决什么问题

发货服务扩容后，每个实例都维护自己的数据库连接，空闲连接也可能占用 PostgreSQL 的连接预算。让各实例把普通订单读写发给 PgBouncer，按事务借用后端连接。同一个事务里的更新和查询使用同一个 PostgreSQL 后端，提交或回滚时归还连接，其他实例可以继续用。如果所有后端都被事务占用，新请求会排队。[PgBouncer 池模式](https://www.pgbouncer.org/features.html)

## 怎么使用

1. 在 PostgreSQL 创建应用库 `orders` 和业务角色 `order_app`，给角色授权订单表所需的操作。在服务网络部署 PgBouncer，把应用连接中的数据库名 `orders` 指向 PostgreSQL。
2. 配置事务池。本例的两个应用连接使用同一数据库和角色，`default_pool_size=1`，因此共享一个后端连接。`default_pool_size` 按数据库与角色的组合计算，`max_client_conn` 限制连到 PgBouncer 的客户端总数。[配置项](https://www.pgbouncer.org/config.html#default_pool_size)
3. 应用继续通过 JDBC 和 HikariCP 获取连接，把 JDBC 地址从 PostgreSQL 改为 PgBouncer。HikariCP 复用应用到 PgBouncer 的连接，PgBouncer 复用到 PostgreSQL 的连接。事务仍由应用负责提交或回滚，事务期间避免等待外部 HTTP 调用。[HikariCP 配置](https://github.com/brettwooldridge/HikariCP#frequently-used)

下面的 [pgbouncer.ini](pgbouncer.ini) 用于隔离的服务网络，`postgres` 是 PostgreSQL 服务名。示例用同一角色登录只读统计控制台，部署时使用独立的监控账户。[官方配置示例](https://github.com/pgbouncer/pgbouncer/blob/pgbouncer_1_26_1/etc/pgbouncer.ini)

```ini
[databases]
orders = host=postgres port=5432 dbname=orders

[pgbouncer]
listen_addr = 0.0.0.0
listen_port = 6432
unix_socket_dir =
auth_type = scram-sha-256
auth_file = /etc/pgbouncer/users.txt
stats_users = order_app
pool_mode = transaction
default_pool_size = 1
reserve_pool_size = 0
query_wait_timeout = 25
```

本地示例的 [users.txt](users.txt) 使用与 PostgreSQL 容器相同的实验密码。Spring Boot 使用 `spring-boot-starter-jdbc` 和 `org.postgresql:postgresql`，连接参数如下。部署时通过密钥配置注入密码，并按环境配置 TLS。[认证文件格式](https://www.pgbouncer.org/config.html#authentication-file-format) · [pgJDBC 连接说明](https://jdbc.postgresql.org/documentation/use/)

```yaml
spring:
  datasource:
    url: jdbc:postgresql://pool:6432/orders
    username: order_app
    password: ${LAB_DB_PASSWORD}
```

依赖 `LISTEN` 的发货工作者继续使用独立的 PostgreSQL 直连或会话池，因为监听注册需要同一个后端会话。常规订单读写可以仍走事务池。SQL `PREPARE` 同样依赖会话。驱动使用协议级命名预编译时，PgBouncer 的 `max_prepared_statements` 需为非零。[监听与补扫实验](../postgres-listen-notify/README.md) · [池模式兼容性](https://www.pgbouncer.org/features.html#sql-feature-map-for-pooling-modes)

## 怎么运行和验证

需要 macOS 或 Linux、Python 3、Docker 和可下载构建依赖的网络。从仓库根目录运行。脚本构建经 SHA-256 校验的 PgBouncer 1.26.1，启动 PostgreSQL 17.12，在隔离的 Docker 网络内通过 `psql` 执行真实 SQL。两个容器均不发布端口，结束后清理临时容器、网络和构建标签。[官方源码及校验文件](https://www.pgbouncer.org/downloads/)

```sh
python3 labs/pgbouncer-transaction-pool/verify.py
```

| 观察时点 | 预期结果 |
| --- | --- |
| A 开启事务，把订单状态从 `PENDING` 改为 `READY`，暂不提交 | A 在事务内读到新状态，独立的 PostgreSQL 直连仍读到 `PENDING`。 |
| A 持有后端，B 用另一条前端连接查询 | 控制台 `SHOW POOLS` 显示 `cl_waiting=1`、`sv_active=1`，表明 B 正等后端。 |
| A 提交并保持前端连接打开 | B 的查询继续，读到已提交的 `READY`，`pg_backend_pid()` 与 A 事务中的后端 PID 一致。 |

实验用一个后端放大排队现象，核对事务内的连接归属、提交后的复用和订单状态的可见性。Spring Boot 配置用于接入参考，实验客户端为 `psql`。实际部署根据数据库容量和事务耗时调整池大小，并观察 `cl_waiting` 和 `maxwait`。[SHOW POOLS 指标](https://www.pgbouncer.org/usage.html#show-pools)

2026-12-02 在 macOS 26.5 ARM64、Docker Engine 27.3.1 和 Python 3.13.7 上实测通过。A 提交前的后端 PID 为 123，独立连接读到 `PENDING`。提交后 B 用 PID 123 读到 `READY`，A 的前端连接仍打开。
