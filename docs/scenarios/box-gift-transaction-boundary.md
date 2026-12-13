# 箱子发布失败，奖品关联为什么还在？

**解决什么业务问题？** 发布入口刚改箱子配置，奖品查询却拿到旧版，或者奖品写入先提交、箱子发布失败后仍留在库里。

**建议怎么使用？** 若奖品必须随箱子一起发布，让校验和写入通过同一个 Spring/MySQL 事务；被调用的方法用 `REQUIRED`，看到外层尚未提交的改动且一起回滚。只有明确要读已发布版本、或让独立审计不随外层撤销，才使用另一个代理 Bean 的 `REQUIRES_NEW`。

| 方案 | 适用条件与代价 | 证据 |
| --- | --- | --- |
| Spring `REQUIRED` + MySQL | 箱子、奖品同库且业务须原子发布；同一数据源和事务管理器 | [实测](../../labs/spring-mysql-box-gift-transaction/README.md)读取 v2；外层失败后箱子回 v1、关联撤销 |
| 独立 Bean `REQUIRES_NEW` | 有明确的独立提交目的，不能依赖调用方尚未提交的修改或其锁 | [JDK 与基于类的代理对照](../../labs/spring-mysql-box-gift-transaction/Verify.java)各自以另一连接读 v1、写的独立行留下 |
| 方法内直接用 `this` 调有标注的方法 | 不是可靠的独立事务方案；默认代理模式不拦这次调用 | 两种代理模式均测得仍用外层连接、读取 v2、写入随外层回滚 |

在后台发布的服务入口创建外层边界。读已发布状态与读本次待发布内容应有不同的接口语义，不能靠一处 `REQUIRES_NEW` 同时满足两者。若还要可靠发送发布事件，先让业务和待发记录同库提交，再由独立投递器处理；参考[落库后发布事件](shipment-outbox-event.md)，但本例没有联调 Broker。若只是受检异常导致两表没有一起回滚，另查[回滚规则](../../labs/spring-jdbc-checked-rollback/README.md)。

运行 `sh labs/spring-mysql-box-gift-transaction/verify.sh`。Spring 5.3.31 + MySQL 8.0.46 验证的是普通读、代理调用和事务回滚，不是线上项目的 Boot 配置、实际奖品写入、接口鉴权或连接池。接口标注不是一概无效；具体实现上的公开方法仍是推荐标注位置。

<a id="pool-acquisition"></a>

## 并发发布时，REQUIRES_NEW 卡在取连接

外层暂停不释放已借的连接。先看 Hikari 池等待与内层方法是否真的进入，再查数据库行锁，不把两种超时混为一谈。必须一起回滚的数据仍用 `REQUIRED`；确有独立提交需求时，给内层留出连接并限制外层并发。[HikariCP＋Spring＋MySQL 实测](../../labs/spring-mysql-box-gift-transaction/README.md#pool-acquisition)对照两线程池大小 2 与 3：观察取连接超时和业务前后状态，不提供生产调参定值。

<a id="after-commit-audit"></a>

## AFTER_COMMIT 执行了 UPDATE/INSERT，审计却查不到

同库且必须留下审计，优先与箱子发布同事务写入；若审计须等发布成功，监听器调用另一个 Bean 的独立事务，不能依赖原连接救场。真实 Spring＋MySQL 对照中，监听器直接插入返回 1，独立连接却读不到；独立事务提交后有且只有一条。需要可恢复的异步交付时，考虑与业务同事务写入待发记录；监听器不是可靠队列。

[环境、运行命令与业务断言](../../labs/spring-mysql-box-gift-transaction/README.md#after-commit-audit) · [真实 Java 示例](../../labs/spring-mysql-box-gift-transaction/AfterCommitVerify.java)。实验使用显式关闭自动提交的隔离数据源，并未证明所有池配置行为相同。
