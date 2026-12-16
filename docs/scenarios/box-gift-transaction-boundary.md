# 箱子发布失败，奖品关联为什么还在？

**解决什么业务问题？** 发布入口刚改箱子配置，奖品查询却拿到旧版，或者奖品写入先提交、箱子发布失败后仍留在库里。

**建议怎么使用？** 若奖品必须随箱子一起发布，让校验和写入通过同一个 Spring/MySQL 事务；被调用的方法用 `REQUIRED`，看到外层尚未提交的改动且一起回滚。只有明确要读已发布版本、或让独立审计不随外层撤销，才使用另一个代理 Bean 的 `REQUIRES_NEW`。

| 方案 | 适用条件与代价 | 证据 |
| --- | --- | --- |
| Spring `REQUIRED` + MySQL | 箱子、奖品同库且业务须原子发布；同一数据源和事务管理器 | [实测](../../labs/spring-mysql-box-gift-transaction/README.md)读取 v2；外层失败后箱子回 v1、关联撤销 |
| 独立 Bean `REQUIRES_NEW` | 有明确的独立提交目的，不能依赖调用方尚未提交的修改或其锁 | [JDK 与基于类的代理对照](../../labs/spring-mysql-box-gift-transaction/Verify.java)各自以另一连接读 v1、写的独立行留下 |
| 发布后异步补记同库审计 | 允许延迟和乱序。发布时须保留每版奖品并安排独立补扫 | [换版后补回旧版审计](#recover-audit) |
| 方法内直接用 `this` 调有标注的方法 | 不是可靠的独立事务方案；默认代理模式不拦这次调用 | 两种代理模式均测得仍用外层连接、读取 v2、写入随外层回滚 |

在后台发布的服务入口创建外层边界。读已发布状态与读本次待发布内容应有不同的接口语义，不能靠一处 `REQUIRES_NEW` 同时满足两者。若还要可靠发送发布事件，先让业务和待发记录同库提交，再由独立投递器处理；参考[落库后发布事件](shipment-outbox-event.md)，但本例没有联调 Broker。若只是受检异常导致两表没有一起回滚，另查[回滚规则](../../labs/spring-jdbc-checked-rollback/README.md)。

运行 `sh labs/spring-mysql-box-gift-transaction/verify.sh`。Spring 5.3.31 + MySQL 8.0.46 验证的是普通读、代理调用和事务回滚，不是线上项目的 Boot 配置、实际奖品写入、接口鉴权或连接池。接口标注不是一概无效；具体实现上的公开方法仍是推荐标注位置。

<a id="pool-acquisition"></a>

## 并发发布时，REQUIRES_NEW 卡在取连接

外层暂停不释放已借的连接。先看 Hikari 池等待与内层方法是否真的进入，再查数据库行锁，不把两种超时混为一谈。必须一起回滚的数据仍用 `REQUIRED`；确有独立提交需求时，给内层留出连接并限制外层并发。[HikariCP＋Spring＋MySQL 实测](../../labs/spring-mysql-box-gift-transaction/README.md#pool-acquisition)对照两线程池大小 2 与 3：观察取连接超时和业务前后状态，不提供生产调参定值。

<a id="after-commit-audit"></a>

## AFTER_COMMIT 执行了 UPDATE/INSERT，审计却查不到

同库且必须留下审计，优先与箱子发布同事务写入；若审计须等发布成功且允许单次回调失败，监听器调用另一个 Bean 的独立事务，不能依赖原连接救场。真实 Spring＋MySQL 对照中，监听器直接插入返回 1，独立连接却读不到；独立事务提交后有且只有一条。若进程可能在执行回调前退出，见[箱子审计补扫](#recover-audit)。

[环境、运行命令与业务断言](../../labs/spring-mysql-box-gift-transaction/README.md#after-commit-audit) · [真实 Java 示例](../../labs/spring-mysql-box-gift-transaction/AfterCommitVerify.java)。实验使用显式关闭自动提交的隔离数据源，并未证明所有池配置行为相同。

<a id="recover-audit"></a>

## 发布成功后进程退出，箱子已经换版，怎样补原来的审计？

**先确认审计是否允许延后。** 同库且必须与发布同时可见，直接写在发布事务最简单。允许独立失败时，可让[提交后的监听器另开事务](#after-commit-audit)。若必须在发布后加工且不能因 JVM 退出漏记，把版本和原奖品随发布一起写入待办，再由独立任务补扫。代价是多存版本内容、安排重试和处理冲突。它只补成功发布的审计。

1. **发布入口**　在 [Spring 事务](../../labs/spring-mysql-box-gift-transaction/AuditRecovery.java)中锁定箱子，改版、换奖品、写[待办](../../labs/spring-mysql-box-gift-transaction/audit-recovery.sql)。同箱同版本核对原内容，重试不新增，冲突不覆盖。不能根据当前奖品反推旧版。
2. **恢复入口**　用没有外层事务的独立线程逐笔处理。MySQL 锁定待办，写审计与标记完成同事务。写入失败整笔回滚，下次继续扫。结果未知时按原箱号和版本[核账](../../labs/spring-mysql-box-gift-transaction/audit-check.sql)。同键不同奖品转人工。跳过锁可能使新版先完成，也可能暂时扫空，不能据此停掉后续扫描。
3. **复现与证据**　2026-12-17，macOS arm64、JDK 21.0.5、Spring 5.3.31、MySQL 8.0.46 和 Connector/J 8.4.0。[四个子 JVM 和独立连接核对](../../labs/spring-mysql-box-gift-transaction/run_mysql.py)确认 v2 发布后审计为零，v3 先完成仍能补回 v2 的原奖品。提交后再次退出，重启未重复写。见[依赖、运行输出和逐版结果](../../labs/spring-mysql-box-gift-transaction/README.md#recover-audit)。

从仓库根目录运行[验证脚本](../../labs/spring-mysql-box-gift-transaction/verify.sh)。

```sh
sh labs/spring-mysql-box-gift-transaction/verify.sh --recover-audit
```

本例使用同库、每箱一件奖品，要求各版能够独立完成并保留历史待办。未测严格按版本顺序处理、多机调度、外部审计服务或消息送达。需要跨服务投递时另查[发货事件方案](shipment-outbox-event.md)的适用条件。
