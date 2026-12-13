# Spring + MySQL：箱子发布失败，奖品保存为什么还能留下？

**解决什么问题？** 运营发布箱子时，外层已把配置改为第 2 版，还没提交。保存或校验奖品时，如果无意开启另一个事务，查询可能还是第 1 版；某笔写入先独立提交后，外层发布失败也撤不掉它。

**怎么用？** 若箱子配置和奖品必须一起发布，在一个 Spring 事务里做校验和写入，参与方法用默认 `REQUIRED`，并使用同一数据源和事务管理器。只有确实要读取已发布状态，或写入**故意独立**的审计记录时，才把相应动作放进由 Spring 管理、经外部调用的另一个 Bean 并使用 `REQUIRES_NEW`。不要把必须与箱子一起发布的奖品关系放进独立事务。

## 最小接法

- 依赖：本例为 Spring Framework `spring-context`、`spring-jdbc`、`spring-tx` 5.3.31、MySQL Connector/J 8.4.0。创建 `JdbcTemplate`、`DataSourceTransactionManager` 和事务代理；实际项目推荐将事务标注放在具体实现的公开方法上，不要求复制示例故意使用的接口标注。
- 发布入口先开启外层事务，更新箱子版本并执行校验/保存。需要加入的读取使用 `REQUIRED` 就能看到本事务刚写的配置；经代理执行的 `REQUIRES_NEW` 暂停外层，另取连接，只能看到当时已提交的版本（本例为 InnoDB READ COMMITTED 普通读）。
- 真正独立的写入需要另一条可用数据库连接，以及不依赖外层未提交数据的设计。如果内层要修改外层已锁住的行，或有外键必须检查外层锁住的父行，可能互相等；本例故意不让独立写入依赖那条锁。没有并发连接池或锁冲突实测，不可据此断言线上连接池容量。
- Spring 默认代理模式拦截从代理进入的方法，不拦截同一个对象内的 `this.xxx()`。本例特意只在接口方法标注，验证了解析标注和调用是否经过代理是两个独立问题。AspectJ 编织不在验证范围。

```sh
sh labs/spring-mysql-box-gift-transaction/verify.sh
```

需要非 root Linux x86_64、JDK 21（含编译器、keytool）、Python 3/pip、curl、sha256sum、dpkg-deb。脚本按固定版本校验 [JAR](artifacts.txt)，在回环 TLS 临时 MySQL 创建两张合成表，不需 Maven 或 Docker。业务探针见 [Verify.java](Verify.java)，初始数据与最后独立 SQL 核对见 [run_mysql.py](run_mysql.py)。

2026-12-13 北京时间在托管 Debian 13 x86_64、OpenJDK 21.0.13.1、Spring 5.3.31、Connector/J 8.4.0、MySQL 8.0.46 实测。每种代理模式都先实测其类型，外层更新到 2 后故意失败：

| 调用方式 | 普通读取与 JDBC 连接 | 外层回滚后奖品关联 |
| --- | --- | --- |
| JDK 接口代理，外部调用接口上的 `REQUIRES_NEW` | 另一连接，看到已提交 v1 | 独立提交的关联留下 |
| 基于类的代理，外部调用相同接口标注 | 同样是另一连接，看到 v1 | 独立提交的关联留下 |
| 通过同一对象的 `this` 直接调上述方法 | 同外层连接，看到未提交 v2 | 一同回滚 |
| 经代理调用 `REQUIRED` | 同外层连接，看到未提交 v2 | 一同回滚 |

新连接最终看见箱子仍为 v1，只保留两条特意独立提交的关联。未验证 Spring Boot 默认代理类型、MyBatis-Plus 映射、真实商品/奖品数据、实际发布接口、AspectJ、连接池耗尽或多数据源。另见 [Spring 5.3.31 事务标注](https://docs.spring.io/spring-framework/docs/5.3.31/reference/html/data-access.html#transaction-declarative-annotations) · [Spring 事务传播](https://docs.spring.io/spring-framework/reference/data-access/transaction/declarative/tx-propagation.html) · [MySQL 一致非锁定读](https://dev.mysql.com/doc/refman/8.0/en/innodb-consistent-read.html)。
