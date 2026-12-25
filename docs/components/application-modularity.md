# 应用模块化

## Apache Pekko Typed

多个工作者在同一进程并发申请同张发货单的箱位时，可按运单查找对应的 Typed Actor，由它按实际到达顺序处理申请和扣减，管理方可在运单完成后停掉该 Actor。运行 [Pekko 运单箱位预约](../../labs/pekko-shipment-reservation/README.md)，核对并发不超占及其他运单自己的状态。[Apache Pekko Typed Actors](https://pekko.apache.org/docs/pekko/current/typed/actors.html)

## Wasmtime

Python 仓库服务可用 Wasmtime 加载一份 WebAssembly 报价规则，再为每次请求创建带独立 fuel 额度的 Store。运行 [Wasmtime 发货报价](../../labs/wasmtime-shipment-rule/README.md)，核对成功、用尽预算、下一次重新执行及调整预算后的结果。 [Wasmtime 执行中断](https://docs.wasmtime.dev/examples-interrupting-wasm.html)

## CEL Java

快送条件由运营配置时，Java 应用可为仓库、箱数、重量和商家开关声明类型，先用 CEL 编译器检查布尔表达式，校验通过后将同一个执行计划用于多笔发货。运行 [CEL Java 快送判断](../../labs/cel-java-shipment-routing/README.md)，核对箱数、重量边界及类型错误。[CEL Java](https://github.com/cel-expr/cel-java/tree/v0.15.0)

## JDK BigDecimal

盲盒列表同时有公开活动价和会员券时，用一次请求生成的有效金额同时显示和排序，不拿零表示没查到券。[场景](../scenarios/box-list-price-view.md) · [Java 21 例程](../../labs/jdk-box-list-pricing/README.md) · [同路径 HTTP 响应](../../labs/jdk-box-list-pricing/README.md#http-personalized-response)

整单满减发布前统一人民币分位，拒绝同版本重复定义同一门槛，错误配置不影响现行报价。[满减门槛冲突实测](../../labs/jdk-promotion-tier-conflict/README.md)。

## JDK 不可变集合快照

[商品类目预览](../scenarios/catalog-category-approval.md#immutable-preview-fields)逐层冻结版本与字段，不让运营草稿改动已生效的同版本数据。[可运行实测](../../labs/jdk-category-preview-snapshot/README.md)。

## ArchUnit

发货模块按 Web、应用、领域和存储分层时，可让应用只依赖领域端口，由存储适配器实现端口。在 JUnit 中用 ArchUnit 读取已编译的类、检查各层允许的访问。运行 [ArchUnit 发货模块分层](../../labs/archunit-shipment-layering/README.md)，核对正常查询返回 `READY`，以及绕过端口的调用被定位到实际方法。[ArchUnit 用户指南](https://www.archunit.org/userguide/html/000_Index.html)

## jte

发货通知服务可以把运单、包裹数和收件人作为 Java 类型传入 jte HTML 模板，Maven 构建生成并编译模板类。运行 [jte 发货邮件](../../labs/jte-shipment-email/README.md)，核对已编译模板的输出、HTML 正文与属性上下文中的转义。示例把渲染的 HTML 交给上层发送流程。[jte 预编译](https://jte.gg/pre-compiling/)

## Eclipse Parsson

客服需要通过 HTTP PATCH 清空运单备注时，可用 Jakarta JSON-P 和 Parsson 解析原始 JSON，再按业务许可校验字段并应用 RFC 7396。运行 [Parsson 运单 Merge Patch](../../labs/parsson-shipment-merge-patch/README.md)，核对省略字段、显式 `null`、通知数组及禁止修改的字段。[RFC 7396](https://www.rfc-editor.org/rfc/rfc7396.html) · [Eclipse Parsson](https://github.com/eclipse-ee4j/parsson)

## ICU4J

Java 仓库后台可以用 ICU4J 的中文拼音 Collator 排列仓库名称，再以稳定仓库 ID 决定同名项顺序。运行 [ICU4J 中文仓库分页](../../labs/icu4j-warehouse-pinyin/README.md)，核对反转输入后的三页结果和两个同名仓库的页边界。 [ICU 排序规则](https://unicode-org.github.io/icu/userguide/collation/)

中文仓库排序规则发生切换时，[绑定规则和目录版本的续页](../../labs/icu4j-warehouse-cursor-revision/README.md)阻止旧游标混页。盘点须看完原名单时，用[ICU4J 联合 H2 保留原名称和位置](../scenarios/warehouse-name-pagination.md#retained-directory)。

### 显示标题的 UTF-8 字节上限

这里限制编码后的字节并保留完整字素簇，不等于标签的打印宽度。运行 [ICU4J 面单标题](../../labs/icu4j-shipment-label-byte-limit/README.md)，核对组合 emoji 和重音字。 [仓名截短后同名](../scenarios/shipment-label-title.md)时先给稳定仓码留出预算。还要[单独核对截短后的名字](../scenarios/shipment-label-title.md#name-content)，避免只留下占位符。

## Guice

Java 发货应用可让独立模块通过 MapBinder 注册各自的履约策略，再由业务服务注入策略表。运行 [Guice 发货履约策略](../../labs/guice-fulfillment-mapbinder/README.md)，核对自提、承运、未注册方式和重复注册报错。 [Guice MapBinder](https://github.com/google/guice/wiki/Multibindings#mapbinder)

## MapStruct

客服仅修改运单地址或电话时，可以让 MapStruct 在编译期生成字段更新代码。用 `@MappingTarget` 接收已加载运单，显式列出允许更新的字段，并用 null 忽略策略保留未提供的字段。运行 [MapStruct + Java 运单 PATCH](../../labs/mapstruct-shipment-patch/README.md)，核对生成类和地址、电话、编号、仓库、状态的更新结果。[MapStruct 参考文档](https://mapstruct.org/documentation/1.6/reference/html/)

## Hibernate Validator

创建运单与部分修改可以共用 DTO，通过 Jakarta Validation 的分组选取对应必填和格式约束。嵌套地址用 `@Valid` 级联，再用 `@ConvertGroup` 转换为地址上的对应分组。运行 [Hibernate Validator + Jakarta Validation](../../labs/hibernate-validator-shipment-request/README.md)，核对缺省字段、已填字段的格式和错误路径。[Hibernate Validator 分组](https://docs.hibernate.org/validator/9.2/reference/en-US/html_single/)

## Spring Modulith

Spring Modulith 以 Java 库形式运行在 Spring Boot 应用内。仓库的[实验 POM](../../labs/spring-modulith/pom.xml)固定 Spring Modulith 1.4.14 和 Spring Boot 3.5.16，使用 JDBC starter 和 Boot 管理的 H2 2.3.232。框架没有独立服务端或客户端，也不需要容器镜像。结构校验只分析编译后的类，订单积分的投递实验使用内嵌 H2。 [兼容矩阵](https://docs.spring.io/spring-modulith/reference/1.4/appendix.html) · [1.4.14 发布记录](https://github.com/spring-projects/spring-modulith/releases/tag/1.4.14)

| 1.4.14 支持的主要功能 | 教程状态 |
| --- | --- |
| 模块发现、依赖验证和显式依赖白名单 | 已有教程 · [在测试中校验订单与积分模块边界](#在测试中校验订单与积分模块边界) |
| 应用事件监听、JDBC 投递登记、失败重投与幂等消费 | 已有教程 · [订单积分实验](../../labs/spring-modulith/README.md#运行实验) · [支付送积分的选型与换号处理](../scenarios/paid-order-reward.md) |
| 已完成投递记录清理 | 已有教程 · [按完成时间清理](../../labs/spring-modulith/README.md#清理已完成的投递记录) |
| 命名接口、嵌套模块和自定义模块发现 | 待补 · [模块模型](https://docs.spring.io/spring-modulith/reference/1.4/fundamentals.html) |
| 向外部消息系统转发应用事件 | 待补 · [应用事件](https://docs.spring.io/spring-modulith/reference/1.4/events.html) |
| 模块集成测试与 `Scenario` | 待补 · [模块测试](https://docs.spring.io/spring-modulith/reference/1.4/testing.html) |
| 生成模块关系图与模块画布 | 待补 · [模块文档](https://docs.spring.io/spring-modulith/reference/1.4/documentation.html) |
| 运行时模块端点与可观测性 | 待补 · [生产功能](https://docs.spring.io/spring-modulith/reference/1.4/production-ready.html) |

### 在测试中校验订单与积分模块边界

同一个 Spring Boot 应用按业务包划分模块时，可以在测试阶段检查静态依赖。订单模块在根包暴露 `OrderPaid`，积分模块监听它来发积分。积分只允许依赖订单模块的公开接口。默认发现策略以应用根包的直接子包识别模块。对默认的封闭模块，`verify()` 检查模块间循环依赖、访问其他模块内部类型和违反显式依赖约束的引用。事件是否投递成功由订单积分集成测试验证。

准备 Java 17+，从仓库根目录运行。沿用实验的 JDBC starter，其中已包含用于结构校验的 `spring-modulith-core`。在积分模块的 [package-info.java](../../labs/spring-modulith/src/main/java/io/github/modulithlab/loyalty/package-info.java) 中声明允许的模块标识。

```java
@ApplicationModule(allowedDependencies = "orders")
package io.github.modulithlab.loyalty;

import org.springframework.modulith.ApplicationModule;
```

在 [ModuleStructureTest](../../labs/spring-modulith/src/test/java/io/github/modulithlab/ModuleStructureTest.java) 的 JUnit 测试方法中构建并校验模块模型。

```java
ApplicationModules.of(ModulithEventLabApplication.class).verify();
```

```bash
./mvnw -f labs/spring-modulith/pom.xml -Dtest=ModuleStructureTest test
```

预期一项测试通过。要观察拦截效果，把积分模块的参数临时改成 `allowedDependencies = {}` 并重跑，预期构建失败，`Violations` 指出 `OrderPaidListener` 引用了 `orders.OrderPaid`，并显示 `Allowed targets: none.`。恢复 `"orders"` 后运行 `./mvnw -f labs/spring-modulith/pom.xml clean verify`，确认结构测试和订单积分集成测试一起通过。

本次在 macOS arm64、OpenJDK 17.0.16、Maven Wrapper 3.9.11 上验证。Maven Central 连接失败后，复用本地缓存。执行上述两条命令时均附加 `-o -B -Dmaven.repo.local="$PWD/target/maven-repository"`。单项测试通过，空白名单使测试报告预期的依赖违规，恢复后 `clean verify` 共通过 5 项测试并完成打包。

- [Spring Modulith 1.4 模块结构验证](https://docs.spring.io/spring-modulith/reference/1.4/verification.html)
- [Spring Modulith 1.4 模块发现与显式依赖配置](https://docs.spring.io/spring-modulith/reference/1.4/fundamentals.html)
