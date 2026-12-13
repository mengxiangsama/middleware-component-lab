# Spring + MySQL：箱子发布失败，奖品保存为什么还能留下？

**解决什么问题？** 运营发布箱子时，外层已把配置改为第 2 版，还没提交。保存或校验奖品时，如果无意开启另一个事务，查询可能还是第 1 版；某笔写入先独立提交后，外层发布失败也撤不掉它。

**怎么用？** 若箱子配置和奖品必须一起发布，在一个 Spring 事务里做校验和写入，参与方法用默认 `REQUIRED`，并使用同一数据源和事务管理器。只有确实要读取已发布状态，或写入**故意独立**的审计记录时，才把相应动作放进由 Spring 管理、经外部调用的另一个 Bean 并使用 `REQUIRES_NEW`。不要把必须与箱子一起发布的奖品关系放进独立事务。

## 最小接法

- 依赖：本例为 Spring Framework `spring-context`、`spring-jdbc`、`spring-tx` 5.3.31、MySQL Connector/J 8.4.0。创建 `JdbcTemplate`、`DataSourceTransactionManager` 和事务代理；实际项目推荐将事务标注放在具体实现的公开方法上，不要求复制示例故意使用的接口标注。
- 发布入口先开启外层事务，更新箱子版本并执行校验/保存。需要加入的读取使用 `REQUIRED` 就能看到本事务刚写的配置；经代理执行的 `REQUIRES_NEW` 暂停外层，另取连接，只能看到当时已提交的版本（本例为 InnoDB READ COMMITTED 普通读）。
- 真正独立的写入需要另一条可用数据库连接，以及不依赖外层未提交数据的设计。如果内层要修改外层已锁住的行，或有外键必须检查外层锁住的父行，可能互相等；本例故意不让独立写入依赖那条锁。本段无并发连接池或锁冲突实测；连接池另见[下文的固定并发对照](#pool-acquisition)，也不能据此断言线上池容量。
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

新连接最终看见箱子仍为 v1，只保留两条特意独立提交的关联。默认模式未验证 Spring Boot 默认代理类型、MyBatis-Plus 映射、真实商品/奖品数据、实际发布接口、AspectJ 或多数据源；连接池耗尽另见[固定并发实验](#pool-acquisition)。另见 [Spring 5.3.31 事务标注](https://docs.spring.io/spring-framework/docs/5.3.31/reference/html/data-access.html#transaction-declarative-annotations) · [Spring 事务传播](https://docs.spring.io/spring-framework/reference/data-access/transaction/declarative/tx-propagation.html) · [MySQL 一致非锁定读](https://dev.mysql.com/doc/refman/8.0/en/innodb-consistent-read.html)。

<a id="pool-acquisition"></a>

## 两个箱子同时发布，为什么独立审计都在等连接？

**解决什么问题？** 两个发布请求各自改一条箱子记录，都还没提交。此时二者都想开 `REQUIRES_NEW` 写独立审计，但 HikariCP 只有两条连接。外层挂起时不归还连接，内层 SQL 还没执行就可能报取连接超时。这与 MySQL 已收到 SQL 再等行锁，不是同一件事。

**建议怎么使用？** 必须跟箱子同进退的关联数据用同一事务的 `REQUIRED`。真正允许独立留下的审计才选择 `REQUIRES_NEW`：先限制并发外层事务并预留可用的内层连接（也要考虑同池其他借用者），并保持审计不依赖外层未提交的数据或锁。也可以按业务语义选择外层结束后再写，或采用同库 Outbox 等方式；后者适用于与**成功发布**绑定的可靠事件，不替代失败也须独立留痕的审计。

- **接入最小配置**：在同一个 `HikariDataSource` 上构建 `DataSourceTransactionManager` 与 `JdbcTemplate`。示例用 `TransactionTemplate` 显式选择传播行为；前一实验独立验证过代理，不把模板实验当成 Boot 自动配置或代理测试。依赖同上一节，再加 HikariCP 6.3.3 和 SLF4J API 2.0.17。这里池上限取 2 或 3、取连接超时 `1500 ms`，仅为固定并发的实验值。
- **定位**：看连接池活跃数、空闲数和等待数（本例读 Hikari MXBean），并记录异常是否出现在事务创建、业务 SQL 是否真的进入。取连接超时时不要盲调数据库锁等待；改成同事务前先确认独立提交是否是业务要求。若已进入 SQL，再查 MySQL 锁和长事务；即使还有连接，内层若需要外层锁住的行，也无法靠增加连接解决。
- **核对实际数据**：两个请求分别更新不同箱子，每个外层最后故意回滚。独立审计写入不带指向被锁箱子的外键，以免把取连接等待和行锁等待混在一起；不是建议生产去掉外键。

```sh
sh labs/spring-mysql-box-gift-transaction/verify.sh --pool
```

| 两个外层同时持有连接 | 内层看到什么 | 两个外层回滚后 |
| --- | --- | --- |
| 池 2，`REQUIRES_NEW` | 真实观察到两个 Hikari 等待者，空闲为 0；两边抛取连接超时，内层业务代码零次执行 | 箱子仍是 v1，没有审计 |
| 池 2，`REQUIRED` | 两边都复用各自原 JDBC 会话，看见尚未提交的 v2 | 箱子仍是 v1，同事务写入全部回滚 |
| 池 3，`REQUIRES_NEW` | 两个外层持续占连接；内层轮流借同一条额外会话、都读已提交 v1 | 箱子仍是 v1，两条有意独立提交的审计均保留 |

[并发门槛与断言](PoolVerify.java)确保两外层都拿到连接才让内层继续，退出后验证归还，再用独立 MySQL 连接核对六个箱子的版本和留下的两笔审计。**2026-12-13** 在托管 Debian 13 x86_64、JDK 21.0.13.1、Spring 5.3.31、HikariCP 6.3.3、Connector/J 8.4.0、MySQL 8.0.46 回环 TLS 实测。一层嵌套、固定两个外层、没有后台借用者。不代表池设为「请求数＋1」在所有吞吐或深层嵌套都够用，也未验数据库行锁竞争、生产容量、真实发布、Boot 或多数据源。参考 [Spring 传播与连接池提醒](https://docs.spring.io/spring-framework/reference/data-access/transaction/declarative/tx-propagation.html) · [HikariCP 连接池容量](https://github.com/brettwooldridge/HikariCP/wiki/About-Pool-Sizing)。
