# MySQL + HikariCP：发货报表失败后别把命名锁留在连接池里

## 这个组件在项目中解决什么问题

同一仓库的一天报表只能由一个作业生成。作业拿到 MySQL 命名锁、写了一部分又失败，回滚后没有任何报表，却迟迟不能补跑。原因可能是连接归还池中但物理会话没有关闭，锁还在这个会话上。借回同一会话甚至能再次拿到同名锁，从而掩盖漏释放。

## 怎么使用

1. 仅在所有执行者连同一个 MySQL 实例、临界区够短时使用。固定构造不超过 64 字符的锁名，如 `应用:任务:仓库:业务日期`。不要让请求任意传入锁名，不要让慢 HTTP 或文件生成长时间占着池连接。
2. 从 HikariCP 借一个连接，在该连接执行 `SELECT GET_LOCK(?, 0)`。仅返回 1 才进入；0 表示当前拿不到，安排按业务日期重试；NULL 或异常不是拿到锁。所有分支都保留任务身份及事务结果。
3. 用同一个连接执行业务事务，成功提交、失败回滚；接着在 `finally` 中用这个连接逐次配对 `SELECT RELEASE_LOCK(?)`，核对返回值 1 后归还。不要嵌套地重复获取相同锁。若因断线或执行失败无法确认释放，隔离并驱逐该物理连接，不把它当干净连接复用。不要在共享连接上用 `RELEASE_ALL_LOCKS()` 代替精确配对。
4. `SELECT IS_USED_LOCK(?)` 可核对持有会话；另用独立连接验证能重领，最终查该仓该日结果的条数和金额。命名锁不是业务幂等，本例还用主键 `(warehouse,business_day)` 防重复发布；跨实例、故障转移或更长作业应另设计任务表、租约和写入校验。

依赖 `com.zaxxer:HikariCP:7.1.0`、`com.mysql:mysql-connector-j:8.4.0`；脚本也准备独立 MySQL 8.0.46。Linux x86_64 非 root，JDK 21、Python 3、curl、dpkg-deb 和下载网络：

```sh
sh labs/mysql-hikari-report-named-lock/verify.sh
```

[Java 接入和断言](Verify.java)用连接数为 1 的池稳定复用物理会话，并从独立 JDBC 连接核对所有权和结果。[Python 启动器](verify.py)只连接该次隔离实例，JDBC 回环 TLS 不代替生产环境的服务端身份验证。

## 验证结果

Debian 13.7 x86_64、JDK 21.0.13.1、MySQL 8.0.46 InnoDB、HikariCP 7.1.0、Connector/J 8.4.0：

- 错误对照：主动回滚和提交都没有释放锁，连接归还后另一个会话仍拿不到。原会话可重入一次；释放一次仍挡住另一会话，两次才清空。
- 修正：报表写入后故意失败，确认报表还没有行、锁也已释放。另一个会话拿锁后只提交一条 ¥12.50 的结果。

只实测真实 MySQL 单实例和单连接池复用，未注入网络中断、驱逐失败、主从切换、连接代理或外部报表发布。[MySQL 命名锁](https://dev.mysql.com/doc/refman/8.0/en/locking-functions.html) · [HikariCP 连接归还代码](https://github.com/brettwooldridge/HikariCP/blob/HikariCP-7.1.0/src/main/java/com/zaxxer/hikari/pool/ProxyConnection.java#L241-L269)。
