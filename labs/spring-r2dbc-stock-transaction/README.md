# Spring R2DBC + H2 原子保存订单与库存

## 在项目中解决什么问题

响应式订单服务要在同一次提交中写入订单并占用库存。库存不足时，扣减语句的影响行数为 0，服务向上游返回业务拒绝，已插入的订单也要回滚。Spring 的 `DatabaseClient` 执行带参数的 SQL，`R2dbcTransactionManager` 把同一个连接工厂的事务连接绑定到 Reactor 订阅上下文。

## 怎么使用

1. 项目加入 `org.springframework:spring-r2dbc:7.1.0` 和数据库对应的 R2DBC 驱动。实验用 `io.r2dbc:r2dbc-h2:1.1.0.RELEASE` 运行内存 H2。用同一个 `ConnectionFactory` 创建 `DatabaseClient` 和 `R2dbcTransactionManager`，再由事务管理器创建 `TransactionalOperator`。[Spring R2DBC 数据访问](https://docs.spring.io/spring-framework/reference/data-access/r2dbc.html)
2. 在同一 Publisher 内依次插入订单和执行 `UPDATE ... WHERE available >= :quantity`。检查影响行数，库存不足时发出业务异常。将整个 Publisher 交给事务操作器。
3. 让业务异常传到事务边界并完成回滚，再把它转换为拒绝响应。例如将 `onErrorReturn` 接在 `transactional(...)` 返回的 Publisher 之后。调用 WebFlux 接口时，把这个 Publisher 返回给框架订阅。[Spring 编程式事务](https://docs.spring.io/spring-framework/reference/data-access/transaction/programmatic.html#tx-prog-operator)

```java
return transactions.transactional(reserve(database, orderNo, quantity))
        .onErrorReturn(InsufficientStock.class, false);
```

将错误恢复放在事务内，会把库存不足转换为正常完成。对本例业务异常，这会提交已经执行的订单写入。测试把这种写法放在最后作为对照，然后在事务之外核对数据库中的订单和库存。[测试代码](src/test/java/io/github/middlewarelab/r2dbc/StockTransactionTest.java)

## 怎么运行和验证

准备 JDK 17，在仓库根目录运行。

```sh
./mvnw -B -ntp -f labs/spring-r2dbc-stock-transaction/pom.xml clean test
```

初始库存为 4。测试通过 R2DBC 发出真实 H2 SQL，并在每次事务结束后重新查询订单列表和库存。

| 操作 | 库存 | 实际订单 |
| --- | ---: | --- |
| 成功占用 2 件 | 2 | 已提交的订单 |
| 尝试占用 3 件，在事务外处理拒绝 | 2 | 仅原订单，第二笔回滚 |
| 再尝试占用 3 件，在事务内处理拒绝 | 2 | 原订单及对照留下的订单 |

2026-12-03 在 macOS 26.5 ARM64、JDK 17.0.16、Spring Framework 7.1.0、R2DBC H2 1.1.0.RELEASE 与 H2 2.4.240 实测。实验验证单库提交与回滚，H2 作为本地演练数据库。[Spring Framework 7.1.0](https://github.com/spring-projects/spring-framework/releases/tag/v7.1.0) · [R2DBC H2](https://github.com/r2dbc/r2dbc-h2)
