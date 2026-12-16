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

支持非 root macOS arm64 和 Linux x86_64。需要 JDK 21（含编译器和 keytool）、Python 3/pip、curl、sha256sum 或 shasum。Linux 另需 dpkg-deb，Mac 需 tar 和 shasum。脚本按固定版本校验 [JAR](artifacts.txt)，在回环 TLS 临时 MySQL 创建两张合成表，不需 Maven 或 Docker。业务探针见 [Verify.java](Verify.java)，初始数据与最后独立 SQL 核对见 [run_mysql.py](run_mysql.py)。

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

<a id="after-commit-audit"></a>

## 箱子发布成功，AFTER_COMMIT 明明插入 1 行，审计为什么没落库？

**解决什么问题？** 发布事务成功后，监听器读得到新箱子，JDBC 也返回插入一行，但独立查询没有审计。监听时点在提交后，不代表 Spring 已解绑原连接，也不代表后续 JDBC 操作会自动再提交。

**怎么使用？** 先区分审计能否和发布同提交。若审计记录是发布必须留下的证据且同库，优先在发布事务内写入，不依赖监听器。如果副作用只允许在看到已提交的箱子后执行，并能容忍独立失败，用 `@TransactionalEventListener(phase = AFTER_COMMIT)` 接收事件，再调用另一个受 Spring 代理的公开 `@Transactional(propagation = REQUIRES_NEW)` 方法，或通过配置成新事务的 `TransactionTemplate` 显式提交（本例验证前者）。使用 `(box_id, revision)` 唯一键防同一版重复写；权限和不可变的版本来源应在业务入口核对。

1. 发布服务在事务中写箱子/奖品，发布含箱子号和版本的同进程事件。普通回滚不会触发 `AFTER_COMMIT`，无事务发布默认也不执行（未启用 `fallbackExecution`）。
2. 监听器只交接已提交的标识。不要把直接调用 JDBC、`this` 自调用或普通 `REQUIRED` 当作获得第二次可靠提交的手段；活动事务资源可能仍绑定当前线程。新事务写入前按业务规则校验版本，别把监听到的旧事件关联成当前版本。
3. 如果回调可能漏执行而审计必须补齐，见[同库待办和补扫](#recover-audit)。需要跨服务通知时，参考[待发记录](../../docs/scenarios/shipment-outbox-event.md)、独立投递和幂等消费。单个本地 Spring 监听并无持久化重试；主进程可能在提交后到监听器之间停止。独立写失败也不会回滚已经提交的发布。连接池需要为新连接留余量，另见[连接池对照](#pool-acquisition)。

```sh
sh labs/spring-mysql-box-gift-transaction/verify.sh --after-commit
```

最小依赖同本目录：JDK、Spring 5.3.31 的 Context/JDBC/Tx/AOP 依赖、MySQL Connector/J 8.4.0，脚本从锁定列表下载到临时目录校验并运行。**2026-12-14 实测**（OpenAI 托管 Debian 13.7 x86_64、OpenJDK 21.0.13.1、MySQL 8.0.46 InnoDB TCP/TLS）：[Java 监听器和代理](AfterCommitVerify.java)以明确设置 `autoCommit=false` 的隔离 `DriverManagerDataSource` 对照。直接在监听器写入，实际和发布用同一个连接，返回更新 1，但 JVM 退出后独立连接查不到审计。通过另一 Bean 新事务用不同连接，已提交箱子对应一条审计，同版本再触发仍只有一条。发布回滚保留旧版本、无审计；非事务发布也没有触发监听器。测试不是连接池/各驱动默认值对照，不声称所有连接配置都必然丢数据；应用不能把连接清理行为当提交协议。未验证生产 Boot、真实审计、消息投递、崩溃恢复或多实例投递。

[Spring 5.3.31 TransactionalEventListener](https://docs.spring.io/spring-framework/docs/5.3.31/javadoc-api/org/springframework/transaction/event/TransactionalEventListener.html) · [TransactionPhase](https://docs.spring.io/spring-framework/docs/5.3.31/javadoc-api/org/springframework/transaction/event/TransactionPhase.html#AFTER_COMMIT) · [Spring 5.3.31 事务事件实现](https://github.com/spring-projects/spring-framework/tree/v5.3.31/spring-tx/src/main/java/org/springframework/transaction/event)。

<a id="recover-audit"></a>

## 箱子发布后进程退出，怎么补回旧版奖品审计？

**解决什么业务问题？** 箱子 1 的第 2 版奖品是 `jade`。MySQL 提交成功，进程却在 `AFTER_COMMIT` 写审计前退出。等到恢复时，箱子已换成第 3 版 `amber`。按箱子号查当前关联会把旧版奖品记错，只处理当前版本又会漏掉第 2 版。

**建议怎么使用？** 如果成功发布时就必须有最终审计，在同库发布事务里直接写，步骤最少。只有需要在发布后加工、允许延迟、各版能独立完成时，才保存带原版内容的待办，由独立任务补扫。上面的[新事务监听器](#after-commit-audit)解决回调执行后怎样提交，无法保证回调一定执行。必须为失败尝试留痕的业务还要单独记录尝试，本例只记成功版本。

### 如何接入

- **发布入口**　在同一个 Spring `TransactionTemplate`、同一数据源内调用 [AuditRecovery.publish](AuditRecovery.java)。按箱子号锁定配置，确认版本只前进一步，替换奖品并在 [audit_work](audit-recovery.sql) 插入 `(box_id, revision, gift)`，一起提交或回滚。例中每箱只有一个当前奖品，使用合成的唯一奖品编号。多奖品场景需要保存完整版本明细。版本号和内容须来自已授权的发布请求。
- **原号重试**　同一箱子和版本只留一条待办。即使当前已是 v3，也能比较 v2 原来的奖品。内容一致返回未新增，改内容或历史待办缺失时拒绝。不要覆盖历史或直接分配新版本重试。本例保留已完成待办，清理前需要另定历史查证与去重策略。
- **补扫入口**　由启动恢复任务和周期任务从干净线程调用 [processOne](AuditRecovery.java)。本例使用 `READ COMMITTED`，一次事务处理一行。默认传播会加入外层事务，因此检测到活跃事务或绑定的本数据源资源时拒绝运行。不要在原来的提交回调中直接执行这段补扫。使用 `(state, box_id, revision)` 索引，只从待办读当时的奖品。
- **并发与失败**　`FOR UPDATE SKIP LOCKED` 允许第二个工作线程先处理 v3。扫空只表示这次没取到行，需定期从待办重查。审计插入和标记 `DONE` 在同一个本地事务中，异常向外抛出后整笔回滚。提交结果未知时先核对原键，恢复后再扫。生产应限制每轮处理量，对暂时错误做有界退避并监控积压。要求严格顺序时不能直接采用该抢占方式。
- **冲突**　已存在同键审计时按内容核对。相同才补标完成，不同则保留双方并转 `REVIEW`，不覆盖、不当成功。核查时对照原发布凭证和待办，不能用最新奖品裁决。后续人工处理未实现。

### 运行与核对

在仓库根目录运行。需要非 root 用户、JDK 21（含 javac、keytool）、Python 3 和 pip、curl、压缩包解包和 SHA-256 校验工具。macOS arm64 复用[临时发行包入口](../mysql-commission-settlement/mysql-macos-env.sh)，Linux x86_64 复用[原入口](../mysql-commission-settlement/mysql-env.sh)并需要 dpkg-deb。下载 [Spring 5.3.31 及 Connector/J 8.4.0](artifacts.txt)、MySQL 8.0.46 和 PyMySQL 1.1.2，不需要已安装的 MySQL 服务。

```sh
sh labs/spring-mysql-box-gift-transaction/verify.sh --recover-audit
```

[启动脚本](verify.sh)使用临时数据目录和随机回环端口。四个独立子 JVM 依次访问同一临时 MySQL，沿用[事务管理器和数据源](AfterCommitVerify.java)。[验收入口](run_mysql.py)在每个 JVM 退出后另开 MySQL 连接核对箱子版本、当前奖品、每条待办与审计。退出码 41 和 42 是实验主动制造的中断，只有阶段和数据库状态都符合预期，外层脚本才返回 0。请只在实验子进程使用 `halt`。

接入时运行[逐版核账 SQL](audit-check.sql)。按箱子和版本同时关联，逐行核对原奖品、状态和审计奖品。实验在四个阶段都执行这份查询，退出后清理测试库。

### 2026-12-17 实测

macOS 26.5 arm64、OpenJDK 21.0.5、Spring Framework 5.3.31、MySQL 8.0.46 InnoDB 回环 TLS、Connector/J 8.4.0、CPython 3.13.7、PyMySQL 1.1.2。完整下载和预取依赖两种运行方式均已核对。

| JVM 阶段 | 业务变化 | 新连接看到的结果 |
| --- | --- | --- |
| 发布 | 箱子 2 故意回滚。箱子 1 发布 v2，真实提交监听器尚未写审计便终止 JVM | 箱子 2 仍是 v1 且无待办。箱子 1 的 `jade` 已生效，待办一条，审计零条 |
| 换版与争抢 | v3 发布后重放 v2，原内容不改库，异内容被拒。第一线程插入 v2 审计后暂停，第二线程跳过锁提交 v3，第一线程随后抛错 | 仅 `amber` 已审计。v2 仍待处理。按箱子号连当前奖品会错取 `amber`，待办保留 `jade` |
| 重试 | 补扫 v2，提交后还没回传就终止 JVM | 箱子 1 当前仍为 v3。v2 `jade` 和 v3 `amber` 各一条审计且均已完成 |
| 再次启动 | 先扫不到重复任务，再给箱子 2、3 各预置一条已有审计 | 相同的 `opal` 仅一条。箱子 3 的 `ruby` 待办进入 `REVIEW`，旧审计 `other` 不变 |

```text
PASS AFTER_COMMIT exit=41: v2 jade pending, 0 audits; rolled back box 2 stays v1
PASS replay v2 unchanged, altered v2 rejected, nested sweep refused
PASS concurrent sweep: v3 committed, v2 insert rolled back, rescan required
PASS pending v2=jade, joining to current gives v3=amber; only amber audited
PASS retry exit=42: active=v3 amber, audit v2 jade and v3 amber once each
PASS restart: no duplicate; matching opal done, ruby vs other retained for review
```

本次还在同一台 Mac 回归默认代理、`--pool`（HikariCP 6.3.3）和 `--after-commit` 三种模式。上述新路径使用独立 JDBC 连接，不测连接池容量。本次未在 Linux 复跑。补扫由验收脚本显式触发，未测持续调度、数据库掉电、多机接管、跨库审计、外部 Broker 投递或生产发布。跨服务交付另见[发货 Outbox](../../docs/scenarios/shipment-outbox-event.md)，其消息证据不覆盖箱子场景。

[Spring 事务事件](https://docs.spring.io/spring-framework/docs/5.3.31/javadoc-api/org/springframework/transaction/event/TransactionalEventListener.html) · [官方事件测试](https://github.com/spring-projects/spring-framework/blob/v5.3.31/spring-tx/src/test/java/org/springframework/transaction/event/TransactionalEventListenerTests.java) · [TransactionTemplate 源码](https://github.com/spring-projects/spring-framework/blob/v5.3.31/spring-tx/src/main/java/org/springframework/transaction/support/TransactionTemplate.java) · [MySQL 锁定读](https://dev.mysql.com/doc/refman/8.0/en/innodb-locking-reads.html) · [InnoDB 错误回滚范围](https://dev.mysql.com/doc/refman/8.0/en/innodb-error-handling.html)
