# Hibernate ORM + H2 一次读取运单和包裹明细

## 项目中解决什么问题

发货详情页需要同时显示多条运单和各自的包裹。如果先查 3 条运单，再逐条访问懒加载包裹列表，Hibernate 会再查 3 次，这就是关联读取中的 N+1。已知接口需要包裹详情时，可以在该次查询中显式选用 `left join fetch`。

## 怎么一起用

1. 引入 `org.hibernate.orm:hibernate-core:7.4.17.Final` 和 `com.h2database:h2:2.5.252`。在示例中用 Jakarta Persistence 注解把 `Shipment.parcels` 映射成 `LAZY` 的一对多关联。
2. 详情查询传入当前所需运单的 ID，用 `left join fetch` 在读取运单时一并加载包裹。左连接也会保留包裹列表为空的运单。

   ```sql
   select s from Shipment s
   left join fetch s.parcels
   where s.id in :ids
   order by s.id
   ```

3. 开启 `hibernate.generate_statistics`，在准备数据后重置统计。两种查询每次分别开启新的 `Session`，读完整个结果后比较 `getPrepareStatementCount()`。此例关闭关联批量抓取和二级缓存，便于观察 SQL 数量。

实验验证的是固定 ID 集合的详情读取。把集合 fetch join 用在分页接口上时，Hibernate 7.4 的处理取决于目标数据库是否支持在子查询中使用分页语法。可按目标方言核对生成的 SQL 和父记录分页边界。[Hibernate 7.4 HQL 分页说明](https://docs.hibernate.org/orm/7.4/querylanguage/html_single/)

## 运行与验证

在仓库根目录使用 JDK 17 执行。

```bash
./mvnw -B -ntp -f labs/hibernate-shipment-fetch-plan/pom.xml clean test
```

在 macOS ARM64、JDK 17.0.16 实测，普通查询逐条读取包裹时准备了 4 条 JDBC 语句，显式 `left join fetch` 准备了 1 条。两个读法都返回运单 101 的包裹 1001、1002，运单 102 的包裹 2001，以及包裹列表为空的运单 103。

参阅 [Hibernate ORM 7.4 发布说明](https://hibernate.org/orm/releases/7.4/)、[Hibernate 关联抓取指南](https://docs.hibernate.org/orm/7.4/introduction/html_single/) 和 [Statistics API](https://docs.hibernate.org/orm/7.4/javadocs/org/hibernate/stat/Statistics.html)。
