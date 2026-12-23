# Connector/J 发货文件分批写入，失败时整单回滚

**解决什么问题？** 仓库要求一份已验收的小文件全进或全退。第一组登记发货行 A，第二组的 B 与旧单冲突，后面还有 C。Java 收到批处理异常时，A 可能早已提交，默认配置下 C 甚至也进了库。接口不能一边提示“导入失败”，一边悄悄登记了两票。

**怎么使用？** [Java 导入示例](ShipmentBatch.java)用 Connector/J 分组发送 INSERT，把所有批次放进同一个 InnoDB 事务。只有全部写入且提交成功才回成功。任何写入异常都回滚整份，不能按异常数组推断已经提交了哪条。

1. Java 项目添加 Maven 依赖 `com.mysql:mysql-connector-j:8.4.0`。连接从受控数据源取得，生产环境校验证书和主机名；例程只在本机回环用临时 CA。建 InnoDB 表，主键为 `(supplier_id, order_line)`，运单用文本；可参考[初始化代码](run.py)。
2. 在导入服务内，先解析并验整份文件，再从同一连接依次运行 `setAutoCommit(false)`、绑定参数与 `addBatch()`、多次 `executeBatch()`、最后 `commit()`。批次大小只控制何时发送，不能决定业务提交边界。不要换连接或在循环中提交。
3. 唯一键冲突时 `rollback()`，保留已有 B 的 `000042`，让运营更正后再整份提交。若走 Spring 事务，让批写与事务管理器用同一数据源，不要在事务内部吃掉异常；受检 `SQLException` 要明确纳入回滚。提交响应丢失与明确拒绝不同，应按持久化批次回执先核账，本例未实现该回执。

## 运行和核对

非 root 的 Linux x86_64，准备 Java 21、Python 3（含 pip）、curl、dpkg-deb、sha256sum 和依赖下载网络。从仓库根执行：

```sh
sh labs/mysql-shipment-jdbc-batch/verify.sh
```

2026-12-24 实测：Debian 13 x86_64、OpenJDK 21.0.13.1、Connector/J 8.4.0、MySQL 8.0.46 / InnoDB，TLS 回环。每次测试使用不同的合成供应商。另一条连接用原始运单文本核对落库，不用应用日志当回执。

| 写法 | 第二组异常里的 `getUpdateCounts()` | 另一连接看到的发货行 |
| --- | --- | --- |
| 自动提交、驱动默认 | `[-3, 1]` | A、原 B、C |
| 自动提交、`continueBatchOnError=false` | `[]` | A、原 B |
| 自动提交、`rewriteBatchedStatements=true` | `[-3, -3]` | A、原 B |
| 单事务、驱动默认 | `[-3, 1]` | 仅原 B |
| 单事务、批写重写 | `[-3, -3]` | 仅原 B |

`-3` 表示执行失败，`1` 表示该语句报告写入一行，不代表事务已提交。同一份改成 A、D、C 后，事务内可见新三行，另一连接提交前只见 B，提交后才见到 A、B、C、D。原 B 在所有对照中不变。

参考 [Connector/J 批处理选项](https://dev.mysql.com/doc/connector-j/en/connector-j-connp-props-statements.html#cj-conn-prop_continueBatchOnError)、[批写重写选项](https://dev.mysql.com/doc/connector-j/en/connector-j-connp-props-performance-extensions.html#cj-conn-prop_rewriteBatchedStatements)、[驱动 8.4.0 源码](https://github.com/mysql/mysql-connector-j/blob/8.4.0/src/main/user-impl/java/com/mysql/cj/jdbc/ClientPreparedStatement.java)、[InnoDB 提交与回滚](https://dev.mysql.com/doc/refman/8.0/en/innodb-autocommit-commit-rollback.html)及[官方 JDBC Statement 示例](https://dev.mysql.com/doc/connector-j/en/connector-j-usagenotes-statements.html)。

只实测已解析的小批写库，不含 POI、Spring、MyBatis、并发上传、提交丢回包、服务端预处理或承运商交运。大文件若必须分事务，另做暂存与一次发布，不把半份直接写入对外可见表。
