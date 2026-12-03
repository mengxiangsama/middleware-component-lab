# Caffeine + JDBC 批量加载商品价格

商品列表接口一次需要读取多个 SKU。若在循环里逐个查缓存，每个未命中都可能发起一条 SQL。改用 Caffeine `LoadingCache.getAll`，让缓存先找出本次缺失的键，再把缺失项合在同一次数据库查询。

| 组件 | 在项目中的职责 |
| --- | --- |
| 商品列表服务 | 一次收集页面上的 SKU，调用 `getAll` 拿到 SKU 到价格的映射，按页面需要处理查不到的 SKU。 |
| Caffeine | 复用已缓存价格，将去重后的未命中项交给 `CacheLoader.loadAll`，缓存查询返回的记录。 |
| JDBC 与 H2 | 示例用真实 JDBC `SELECT … WHERE sku IN (…)` 一次加载本批价格，以整数分保存金额。 |

## 接入步骤

1. 声明 [Caffeine 和 JDBC 驱动](pom.xml)。维护一个应用级 `LoadingCache<String, Integer>`，在构建时设置容量。该教程使用 H2 验证 SQL 调用，项目可换成自己的 `DataSource`。
2. 实现 [`CacheLoader.loadAll`](src/test/java/io/github/middlewarelab/caffeinebulk/ProductPriceBatchTest.java)，把缺失 SKU 用 JDBC 绑定参数传入同一个 `IN` 查询，返回已查到的 SKU 和价格。
3. 列表入口调用 `getAll(skus)`。对没有对应记录的 SKU，返回映射中没有该键。若要避免反复查长期不存在的 SKU，要为「无记录」设计可区分于价格的结果和生命周期。
4. 将批次大小限制在应用及数据库可以接受的范围内。此处测量单次列表调用的查询数，缓存实例与数据更新的失效策略需另行配置。

## 运行与验证

在仓库根目录用 JDK 17 运行。

```sh
./mvnw -B -ntp -f labs/caffeine-bulk-product-prices/pom.xml clean test
```

| 列表请求 | 实际 JDBC 查询 | 返回 |
| --- | --- | --- |
| A、A、B | 一条，参数为 A、B | A=4900，B=5200 |
| B、C、UNKNOWN | 一条，参数为 C、UNKNOWN | B=5200，C=9900 |
| A、C | 无 | A=4900，C=9900 |

JUnit 在 JDBC 查询成功返回时记录参数集合，并断言本次总共执行两条查询。

## 官方资料

- [Caffeine Loading 策略与 `getAll`](https://github.com/ben-manes/caffeine/wiki/Population#loading)
- [Caffeine 3.3.1 发行说明](https://github.com/ben-manes/caffeine/releases/tag/v3.3.1)
