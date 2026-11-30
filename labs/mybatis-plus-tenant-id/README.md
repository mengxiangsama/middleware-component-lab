# MyBatis-Plus + Spring Boot 4 多租户订单与雪花 ID

多个商家共用一张订单表。商家只能查询或修改自己的订单，新增订单还需要一个主键。MyBatis-Plus 用多租户插件为订单 SQL 加上业务归属，用自带的雪花算法给新订单生成主键。Spring Boot 配置数据源和 Mapper，H2 执行 SQL 并保存订单。

## Maven 接入

实验使用 JDK 17、Spring Boot 4.2.0、MyBatis-Plus 3.5.18.1 和 H2 2.5.252。Boot starter 提供 Mapper 自动配置，`mybatis-plus-jsqlparser` 提供多租户拦截器及 SQL 解析能力，本例解析器版本为 JSQLParser 5.4。[完整 POM](pom.xml) · [安装文档](https://baomidou.com/getting-started/install/)

```xml
<dependency>
    <groupId>com.baomidou</groupId>
    <artifactId>mybatis-plus-spring-boot4-starter</artifactId>
    <version>3.5.18.1</version>
</dependency>
<dependency>
    <groupId>com.baomidou</groupId>
    <artifactId>mybatis-plus-jsqlparser</artifactId>
    <version>3.5.18.1</version>
</dependency>
```

## 租户隔离

1. 给订单表加非空的 `tenant_id BIGINT`。新增订单的业务实体只接收订单内容，租户归属由当前服务端上下文提供。[建表 SQL](src/main/resources/schema.sql)
2. 从已认证身份和商家成员关系确认当前租户，在执行 Mapper 前设置上下文，操作结束后清理。实验用明确的租户范围模拟已完成身份确认的请求。[租户上下文](src/main/java/io/github/middlewarelab/mybatistenant/TenantContext.java)
3. 在现有 `MybatisPlusInterceptor` 中加入 `TenantLineInnerInterceptor`。让 `TenantLineHandler.getTenantId()` 返回当前租户的 `LongValue`，缺少租户时拒绝执行。[Spring Boot 配置](src/main/java/io/github/middlewarelab/mybatistenant/TenantOrderApplication.java)
4. 使用普通 `BaseMapper`。对 `tenant_orders` 的查询、更新和删除使用当前租户作为条件。新增时，插件给订单的 `INSERT` 增加 `tenant_id`。自定义新增 SQL 也让插件填入该列，因为默认规则会保留语句已显式提供的租户列。[订单 Mapper](src/main/java/io/github/middlewarelab/mybatistenant/TenantOrderMapper.java) · [多租户插件](https://baomidou.com/plugins/tenant/)

租户 ID 决定数据归属，应由服务端验证。经过其他数据访问路径的查询和写入，也需要相应的租户约束。

租户 101 新增、按主键查询时，日志中的 SQL 如下。主键与订单描述使用 JDBC 参数，租户值来自当前上下文。

```sql
INSERT INTO tenant_orders (id, description, tenant_id) VALUES (?, ?, 101);
SELECT id, description FROM tenant_orders WHERE id = ? AND tenant_id = 101;
```

## 雪花 ID

把订单表主键声明为 `BIGINT`，Java 主键用可空的 `Long`。标记 `@TableId(type = IdType.ASSIGN_ID)`，构造新订单时让 ID 保持 `null`。调用 `mapper.insert(order)` 时，MyBatis-Plus 的默认 `IdentifierGenerator` 先生成主键，再把同一个值写入实体和数据库。[订单实体](src/main/java/io/github/middlewarelab/mybatistenant/TenantOrder.java) · [主键注解](https://baomidou.com/reference/annotation/#tableid) · [默认生成器源码](https://github.com/baomidou/mybatis-plus/blob/v3.5.18.1/mybatis-plus-core/src/main/java/com/baomidou/mybatisplus/core/incrementer/DefaultIdentifierGenerator.java)

```java
@TableId(type = IdType.ASSIGN_ID)
private Long id;
```

HTTP 接口可以把订单 ID 序列化为十进制字符串，以便 JavaScript 完整保留 64 位 ID。[JavaScript 安全整数范围](https://tc39.es/ecma262/multipage/numbers-and-dates.html#sec-number.max_safe_integer)

多实例部署且使用默认生成器时，可以通过 `mybatis-plus.global-config.sequence.worker-id` 和 `mybatis-plus.global-config.sequence.datacenter-id` 显式配置节点编号。每项取 `0–31`，同时运行的实例各用不同的组合。此实验使用默认配置，在一个应用实例内核对两个订单的主键生成和回填。[节点配置读取](https://github.com/baomidou/mybatis-plus/blob/v3.5.18.1/mybatis-plus-core/src/main/java/com/baomidou/mybatisplus/core/MybatisSqlSessionFactoryBuilder.java#L87-L109) · [编号范围](https://github.com/baomidou/mybatis-plus/blob/v3.5.18.1/mybatis-plus-core/src/main/java/com/baomidou/mybatisplus/core/incrementer/DefaultIdentifierGenerator.java#L53-L68)

## 运行与验证

在仓库根目录运行。[集成测试](src/test/java/io/github/middlewarelab/mybatistenant/TenantOrderTest.java) 会启动 Spring Boot 与内存 H2，并打印生成的 SQL。

```sh
./mvnw -B -ntp -f labs/mybatis-plus-tenant-id/pom.xml clean verify
```

| 操作 | 预期结果 |
| --- | --- |
| 租户 101 和 202 各新增一个订单 | 每个订单都自动获得一个不同的 ID，数据库中的 `tenant_id` 与执行时的租户一致。 |
| 两个租户分别查订单 | 各自只查到自己的订单。用另一租户的订单 ID 查询也为空。 |
| 用租户 202 更新或删除租户 101 的订单 | 两次操作均影响 0 行，租户 101 的订单内容保持原样。 |
| 在当前租户更新自己的订单 | 影响 1 行，重新查询可看到修改。 |
| 缺少租户上下文时执行查询 | Mapper 拒绝执行。 |
| 内层租户操作抛出异常 | 恢复外层租户，退出外层后清理上下文。 |

2026-11-30 在 macOS 26.5 ARM64 和 OpenJDK 17.0.16 上实测，两项测试均通过。用 `-Dmybatis-plus.global-config.sequence.worker-id=9 -Dmybatis-plus.global-config.sequence.datacenter-id=4` 执行同一组测试也通过，两个新主键解出的节点编号均为 `(9, 4)`。

## 官方资料

- [MyBatis-Plus 官方多租户样例](https://github.com/baomidou/mybatis-plus-samples/tree/master/mybatis-plus-sample-tenant)
- [MyBatis-Plus 全局主键配置](https://baomidou.com/reference/#idtype) · [ID 生成器接口](https://baomidou.com/guides/id-generator/)
