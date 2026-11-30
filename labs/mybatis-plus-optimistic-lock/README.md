# MyBatis-Plus + Spring Boot 4 防止商品编辑覆盖

两个运营同时打开商品编辑页。A 先改了商品名称，B 的表单仍带着旧名称。让表单带上读取时的版本号，保存时让数据库一并检查主键和版本。B 收到冲突后，可以刷新商品并确认要应用的修改。

Spring Boot 创建数据源并配置 Mapper，MyBatis-Plus 的 `BaseMapper` 提供按主键读取和更新方法，乐观锁插件为更新语句增加版本条件。实验用 H2 实际执行 SQL 并检查写入结果。

## Maven 接入

在 Spring Boot 4 项目中加入与 Boot 主版本对应的 starter。实验使用 Spring Boot 4.2.0、MyBatis-Plus 3.5.18.1 和 H2 2.5.252。H2 驱动由 Spring Boot 管理版本。[完整 POM](pom.xml) · [MyBatis-Plus 安装文档](https://baomidou.com/getting-started/install/)

```xml
<dependency>
    <groupId>com.baomidou</groupId>
    <artifactId>mybatis-plus-spring-boot4-starter</artifactId>
    <version>3.5.18.1</version>
</dependency>
```

## 接入步骤

1. 在商品表添加非空整数 `version` 列。新增行时将版本设为 `0`。实体用 `@TableId` 标记主键，用 `@Version` 标记版本字段。[建表 SQL](src/main/resources/schema.sql) · [商品实体](src/main/java/io/github/middlewarelab/mybatisplus/Product.java)
2. 用 `@Mapper` 注册继承 `BaseMapper<Product>` 的 Mapper，直接用 `selectById(id)` 读取商品。编辑页读取和提交时都携带版本。用 `MybatisPlusInterceptor` 注册 `OptimisticLockerInnerInterceptor`。[商品 Mapper](src/main/java/io/github/middlewarelab/mybatisplus/ProductMapper.java) · [Spring Boot 配置](src/main/java/io/github/middlewarelab/mybatisplus/ProductAdminApplication.java)
3. 保存时校验表单带有原版本，再把商品 ID、原版本和待保存字段交给 `updateById(product)`。该调用依据表单版本检查数据库，并尝试将版本加一。返回 `1` 表示保存成功，返回 `0` 时重新读取，确认记录是否还存在并处理版本冲突。
4. 把冲突返回给调用方。HTTP 编辑接口可以在确认版本冲突后返回 `409 Conflict`，由用户确认要在新版本上应用哪些变更。实验在重新读取后只修改 B 原本想改的描述，保留 A 已保存的名称。[乐观锁插件](https://baomidou.com/plugins/optimistic-locker/)

实际的版本检查随同更新由数据库完成。下面是更新语句的逻辑形状，参数由 MyBatis-Plus 和 JDBC 绑定。

```sql
UPDATE product
SET name = ?, description = ?, version = ?
WHERE id = ? AND version = ?;
```

## 运行与验证

准备 JDK 17，在仓库根目录运行。实验通过 Spring Boot 启动内存 H2 数据源，测试日志会打印生成的更新语句。两份独立读取的实体分别代表 A 和 B 的页面快照。[集成测试](src/test/java/io/github/middlewarelab/mybatisplus/ProductOptimisticLockTest.java)

```sh
./mvnw -B -ntp -f labs/mybatis-plus-optimistic-lock/pom.xml clean verify
```

| 操作 | 影响行数 | 数据库中的商品 |
| --- | --- | --- |
| A 与 B 分别读取 | — | `Wireless Mouse`，描述 `Black`，版本 0 |
| A 保存名称 | 1 | `Wireless Mouse V2`，描述 `Black`，版本 1 |
| B 用原表单保存描述 | 0 | 保留 A 的名称和版本 1，描述仍为 `Black` |
| B 重读后确认保存描述 | 1 | 保留 A 的名称，描述为 `USB-C receiver included`，版本 2 |

2026-11-30 在 macOS 26.5 ARM64 和 OpenJDK 17.0.16 上运行。测试日志中三次更新均包含 `WHERE id=? AND version=?`，影响行数依次为 `1 → 0 → 1`。

插件在执行 SQL 前会回填入参实体的版本。B 的旧实体在被拒绝后也变为版本 1，因此保存结果以影响行数和重新读取的数据为准。发生冲突时，基于新快照处理修改。[3.5.18.1 拦截器源码](https://github.com/baomidou/mybatis-plus/blob/v3.5.18.1/mybatis-plus-extension/src/main/java/com/baomidou/mybatisplus/extension/plugins/inner/OptimisticLockerInnerInterceptor.java)

该实验覆盖同一条商品记录的版本检查。业务里所有参与编辑的写入路径都要推进版本，手写 SQL 更新也要与版本机制配合。按库存余额做原子扣减可以练习 [MyBatis + H2 条件更新](../mybatis-stock-update/README.md)。

多个商家共用一张表时，可接着运行 [MyBatis-Plus 多租户与雪花 ID](../mybatis-plus-tenant-id/README.md)。

## 官方资料

- [MyBatis-Plus 3.5.18.1 发行记录](https://github.com/baomidou/mybatis-plus/releases/tag/v3.5.18.1)
- [MyBatis-Plus 官方乐观锁示例](https://github.com/baomidou/mybatis-plus-samples/tree/master/mybatis-plus-sample-optimistic-locker)
- [BaseMapper 接口](https://baomidou.com/guides/data-interface/) · [Spring Boot 4.2.0 发行记录](https://github.com/spring-projects/spring-boot/releases/tag/v4.2.0)
