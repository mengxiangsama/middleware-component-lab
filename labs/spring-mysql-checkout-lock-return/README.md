# Spring JDBC + MySQL：结算返回“请重试”，不能留下半张单

**解决什么问题？** 下单事务先占用优惠券、写订单草稿，再扣库存。库存争锁超时后，业务代码捕获异常并正常返回“请重试”。默认 MySQL 只撤销等锁失败的那条语句；若 Spring 回调未标记回滚，它会提交此前的草稿和用券。正确结果是优惠券未用、库存 5、没有草稿，释放锁后原请求成功一次。

**怎么使用？** 在同一 MySQL/InnoDB 事务里做订单、券和库存。首选让可重试的运行时异常离开事务，在最外层完成回滚后再映射成“请重试”。使用 `TransactionTemplate` 且必须在回调内把错误翻译成返回值时，确认是预期的 MySQL 1205 后先 `status.setRollbackOnly()`，不要只返回状态码。其他错误不要吞掉。不要把提交响应丢失当作已经回滚。

## 最小接入

- 依赖：`org.springframework:spring-jdbc:6.2.19`（含 Spring 事务依赖）和 `com.mysql:mysql-connector-j:8.4.0`。以同一 `DataSource` 构造 `JdbcTemplate` 和 `DataSourceTransactionManager`，再构造 `TransactionTemplate`；不要使数据库操作绕开其绑定连接。
- 入口：接到稳定结算键后，由**不在既有事务中的**结算入口调用事务模板。券、条件扣减和订单状态均不成功就一起回滚。返回 1205 对应的业务“可重试”前，等事务模板退出；重试在外层按原键、原清单、有限次重新开始。若模板加入外层事务，外层应决定何时响应，内层返回不证明回滚完成。
- 示例行：每个固定请求和一张券、一个 SKU 一一对应。正式系统应按买家与请求键去重并核对业务摘要，不能用请求号代替券和 SKU 主键，见 [结算原方案](../mysql-checkout-reservation/README.md)。示例不调用支付或外部服务。

从仓库根运行：

```sh
sh labs/spring-mysql-checkout-lock-return/verify.sh
```

脚本在临时目录准备 MySQL、校验依赖，使用回环 TLS。夹具每个分支先用独立连接持有指定 SKU 的行锁；仅测试连接设置 `innodb_lock_wait_timeout=1`，验证 MySQL 默认的 `innodb_rollback_on_timeout=OFF`。不改生产服务器配置。见 [完整 Java 调用与旁观核对](Verify.java)。

| 事务怎样处理真实 1205 | 回调退出后，独立连接看到的券／库存／回执 |
|---|---|
| 回调捕获后直接返回 | 已用／5／BUILDING，错误地部分提交 |
| 回调标记 rollback-only 再返回 | 未用／5／无 |
| 异常离开模板，外层才捕获 | 未用／5／无 |
| 两种修法各自释放锁并用原键重试，再重放 | 已用／4／单份 RESERVED，重放不多扣 |

2026-12-19，北京时间 08:00，OpenAI 托管 Debian 13 x86_64、OpenJDK 21.0.13.1、Spring 6.2.19、Connector/J 8.4.0、MySQL 8.0.46 InnoDB。实测编程式事务，不含声明式代理、嵌套事务、Hikari、线上支付、提交断线、生产吞吐或其他驱动的异常映射。若使用 `@Transactional`，让异常穿出代理边界是对应的接入思路，本例未联调该变体。

参考 [Spring 编程式事务示例](https://docs.spring.io/spring-framework/reference/data-access/transaction/programmatic.html)、[Spring 6.2.19 源仓库 TransactionTemplate](https://github.com/spring-projects/spring-framework/blob/v6.2.19/spring-tx/src/main/java/org/springframework/transaction/support/TransactionTemplate.java)、[MySQL InnoDB 错误处理](https://dev.mysql.com/doc/refman/8.0/en/innodb-error-handling.html)。JDBC 底层错误码与死锁差异另见 [Java/MySQL 两 SKU 锁重试](../mysql-checkout-reservation/README.md#lock-retry)。
