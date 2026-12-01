# Spring for GraphQL + H2 批量查询订单仓库

## 在项目中解决什么问题

发货后台的 GraphQL 查询有时只需要订单编号，有时还要展示仓库名称。若每个订单的仓库字段分别查库，读取一页订单就会在列表查询后追加多次查询。只选择订单字段时可以只查订单，选择仓库字段时再用 Spring for GraphQL 的 `@BatchMapping` 合并查询。

## 怎么使用

1. 准备 JDK 17 和 Spring Boot 4.2.0，加入 GraphQL、Web MVC 以及 JDBC starter。Spring Boot 启动 `/graphql` 服务，实验使用 Spring for GraphQL 2.1.0 和 H2 2.5.252。[POM](pom.xml)
2. 在 Schema 中定义 `Query.orders` 和 `Order.warehouse`。用 `@QueryMapping` 返回订单 ID 和内部仓库 ID。客户请求的 JSON 字段由 GraphQL 的选择集决定。[Schema](src/main/resources/graphql/orders.graphqls) · [接入文档](https://docs.spring.io/spring-graphql/reference/controllers.html)
3. 给 `Order.warehouse` 加 `@BatchMapping`。方法接收本次请求中的一批订单，用 `JdbcClient` 查询去重后的仓库 ID，并返回订单到仓库的映射。H2 实际执行 `SELECT id, name FROM warehouse WHERE id IN (?, ?)`。[控制器](src/main/java/io/github/middlewarelab/graphqlbatch/OrderController.java) · [请求内批量加载](https://docs.spring.io/spring-graphql/reference/request-execution.html)

## 怎么运行和验证

从仓库根目录运行。测试会在本机随机端口启动应用，发出真实的 `POST /graphql`，并读取 H2 的 `INFORMATION_SCHEMA.QUERY_STATISTICS` 来核对实际执行次数。

```sh
./mvnw -B -ntp -f labs/spring-graphql-batch-orders/pom.xml clean verify
```

客户端可选择是否包含仓库字段。

```graphql
{
  orders {
    id
    warehouse {
      id
      name
    }
  }
}
```

| 实际请求 | 仓库查询增量 | 结果 |
| --- | --- | --- |
| `{ orders { id } }` | 0 | 只返回三个订单的 ID。 |
| 选择 `warehouse { id name }` | 1 | 订单 101、102 对应 North Hub，103 对应 South Hub，两种仓库 ID 一次查出。 |
| 新的 HTTP 请求选择相同字段 | 1 | 返回相同映射，累计执行 2 次仓库查询。 |

2026-12-01 在 macOS 26.5 ARM64、OpenJDK 17.0.16 上验证通过。[集成测试](src/test/java/io/github/middlewarelab/graphqlbatch/OrderGraphqlBatchTest.java)核对 JSON 和 SQL。临时对照改成逐订单查仓，两种做法返回同样的关联数据，逐单加载执行了 3 次仓库查询。

## 官方资料

- [Spring for GraphQL 控制器和 BatchMapping](https://docs.spring.io/spring-graphql/reference/controllers.html)
- [Spring for GraphQL 2.1.0 发行记录](https://github.com/spring-projects/spring-graphql/releases/tag/v2.1.0)
- [H2 QUERY_STATISTICS](https://h2database.github.io/html/commands.html#set_query_statistics)
