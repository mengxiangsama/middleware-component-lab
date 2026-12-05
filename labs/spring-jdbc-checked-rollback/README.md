# Spring JDBC：发货方法抛出受检异常，默认不一定回滚

## 解决什么问题，怎么使用

创建发货单时，程序先插入单据，后来发现承运服务未配置，向上抛一个受检异常。调用者看到失败，但若只用 Spring 的默认事务规则，单据可能照样提交，只是没有分配记录。让必须回滚的业务异常在事务定义中明确，并用独立连接验证实际留下了什么。

准备 JDK 21、支持并行下载的 curl 和 Maven Central 网络。在仓库根目录执行：

```sh
sh labs/spring-jdbc-checked-rollback/verify.sh
```

真实 Spring Framework 6.2.19 创建代理，Spring JDBC 用 H2 2.3.232 执行事务，不需要 Docker 或 Spring Boot。

## 在哪里接入

1. 配置事务管理器并让应用从 Spring 容器调用代理对象。测试先断言对象确实经过 AOP 代理，使用同一数据源完成订单和承运分配。自调用、绕过代理或在方法内吞掉异常时，不能指望同样拦截。
2. 未调整默认规则时，`RuntimeException` 和 `Error` 会触发回滚；这个例子的 `MissingCarrier extends Exception` 默认只向调用者抛异常，先前写入会提交。确定业务要求整笔撤销时，可在事务入口用 `@Transactional(rollbackFor = MissingCarrier.class)`，优先按具体异常类型表达，不随意扩大到所有情况。
3. 用事务外独立查询核对单据和分配两表。生产要跟踪错误单和补偿路径；如果还有外部消息和远程操作，需要另外设计提交后投递、幂等或补偿，不是 JDBC 回滚能撤销的。

## 如何核对

| 调用方式 | 调用方看到 | 独立连接查到 |
| --- | --- | --- |
| 受检异常、默认 | MissingCarrier | 有发货单，无分配 |
| 受检异常、显式 rollbackFor | MissingCarrier | 两表均无该单 |
| 非受检异常、默认 | IllegalStateException | 两表均无该单 |
| 无异常 | 成功 | 两表都提交 |

仅验证 Spring AOP、数据库写入及指定规则；未测试生产 Spring Boot 配置、分布式事务、真实承运调用或异常被捕获的流程。

[Spring 事务默认回滚规则](https://docs.spring.io/spring-framework/reference/data-access/transaction/declarative/rolling-back.html) · [事务注解](https://docs.spring.io/spring-framework/reference/data-access/transaction/declarative/annotations.html) · [Spring Framework v6.2.19](https://github.com/spring-projects/spring-framework/tree/v6.2.19)
