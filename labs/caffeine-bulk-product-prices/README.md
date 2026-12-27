# Caffeine + JDBC 批量加载商品价格

**解决什么业务问题？** 商品列表接口一次需要读取多个 SKU。若在循环里逐个查缓存，每个未命中都可能发起一条 SQL。

**建议怎么使用？** 价格不变时可改用 Caffeine `LoadingCache.getAll`，让缓存先找出本次缺失的键，再把缺失项合在同一次数据库查询。若多个 SKU 同批改价后不能混显，转到[按版本批量读取](#bulk-price-version)。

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

<a id="bulk-price-version"></a>
## 明细只查一次，为什么一页出现两版商品价？

**解决什么业务问题？** 公开价第 1 版为 A=4900、B=5200 分。先缓存 A，再把两件商品同时涨价 1000 分。列表查询 A、B 时只有 B 回源，于是得到从未发布的 A=4900、B=6200。原例的 SQL 次数断言依然可以成立。

**建议怎么使用？** 单个公开目录、任意 SKU 组合反复出现、同一批必须同版时，按[库代次](#price-generation)、版本和 SKU 复用缓存。只偶尔读取或改价频繁时，优先直接在一致视图内整批查库，省去每次检查版本与争锁的开销。经常重复同一份 SPU 最低价列表时，可改用[整页聚合缓存](../../docs/scenarios/catalog-sku-price-publication.md#price-cache)。

### 在哪里接入

- **发布端**维护一条 `price_head(id=1, generation, revision)` 和按 SKU 唯一的 `product_price(sku, cents)`。先更新版本行拿锁，再改价格，两者同一事务提交或回滚。所有会影响公开结果的写入都走这个入口。示例用[测试夹具的 open 和 stage](src/test/java/io/github/middlewarelab/caffeinebulk/PublishedPricePageTest.java)建表与发布。测试的固定加价只用于制造两版数据，重复提交会再次加价，不能用作业务幂等发布接口。
- **列表服务**每个公开目录复用一个 [PublishedPricePage](src/test/java/io/github/middlewarelab/caffeinebulk/PublishedPricePage.java)。传入返回新连接的工厂，连接默认读已提交数据。单页最多输入 100 项，返回映射按 SKU 去重。列表按自己的原顺序取回结果，重复 SKU 共用价格。价格键还需隔离不同店铺、币种、渠道和访问范围，本例都固定。
- **读请求**先读当前已提交版本，即使缓存全部命中也检查。Caffeine 的 `getAll` 复用该版已有结果。缺项由 `loadAll` 用新 JDBC 事务在 READ COMMITTED 下 `SELECT ... FOR UPDATE` 锁定版本行，确认没切版，再用一条[保留请求编号的参数化查询](#price-key)查缺项，提交后返回给缓存。只给缓存键加版本而不复核回源版本，仍可能把新价填到旧键。
- **切版与失败**若锁到新版本，丢弃本次整页，连命中的 SKU 一起重读一次。再变则抛 `RevisionChanged`，让页面稍后刷新。版本行丢失或 SQL 失败时不返回部分价格，不把故障记作撤价。应先恢复可信数据，回档后不能复用旧的代次与版号组合。已读到完整旧版的在途请求可以结束，跨页快照和结算另作处理。

```java
// 服务初始化时创建一次。请求中只调用 read。
var prices = new PublishedPricePage(dataSource::getConnection);
var page = prices.read(List.of("A", "B", "C", "FREE", "UNKNOWN"));
```

本例把撤价存为 SQL NULL，读取时保留可空整数。返回的 `bySku()` 中，C 为 `OptionalInt.empty()`，FREE 为 `OptionalInt.of(0)`，UNKNOWN 没有键。无行不做负缓存，下次仍会查询。原例的 `getInt` 针对非空列，直接套在可空列上会把撤价当成免费。

### 复现和核对

JDK 17 或 21，仓库 Maven Wrapper 3.9.11，首次运行需要下载网络。[依赖](pom.xml)为 Caffeine 3.3.1、H2 2.5.252 和 JUnit Jupiter 5.12.2。代码放在同一测试包中，从仓库根执行。

```sh
./mvnw -B -ntp -f labs/caffeine-bulk-product-prices/pom.xml clean test
```

| [断言](src/test/java/io/github/middlewarelab/caffeinebulk/PublishedPricePageTest.java) | 2026-12-22 实测结果 |
| --- | --- |
| 只按 SKU 缓存的对照 | `SKU only: A=4900 B=6200`，原本是两件同时改价 |
| 先查 A、A、C，再提交涨价并撤 C，接着查五个 SKU | 第 2 版 A=5900、B=6200，撤价、免费、无行三种结果分开 |
| 再查四个已有行，随后追加 UNKNOWN | 四次请求累计明细 SQL 次数为 1、2、2、3。全命中仍读版本，次数不含版本读取和加锁 |
| 只缓存 A，发布者改价未提交，读者要补 B | 从 H2 会话表观察到读者被该写连接阻塞。提交后整页为第 2 版 5900、6200，回滚后整页为第 1 版 4900、5200 |
| 两次都在读版后、补查前提交涨价 | 一次重试后停止，未执行明细查询。新请求读到第 3 版 6900、7200 |
| 暂时改名明细表，随后恢复 | 查询失败不交半页，恢复后拿到 4900、5200。另删版本行，即使 A、B 已缓存也拒绝返回 |

macOS 26.5 arm64、OpenJDK 17.0.16 和 21.0.5，含原例共 8 个测试通过。原例初验于 2026-12-03。真实 Caffeine 与 H2 内存库多连接联调，使用合成公开价。等待用 H2 会话表的 `BLOCKER_ID` 确认，连续两次改价由测试指定写事务提交时机。锁定同一版本行会让未命中的批次相互等待，示例没有测吞吐量、跨 JVM 或分片切换、灾备回档及 MySQL 的等价行为。

[Caffeine 3.3.1 的批量读取约定](https://github.com/ben-manes/caffeine/blob/v3.3.1/caffeine/src/main/java/com/github/benmanes/caffeine/cache/LoadingCache.java) · [H2 2.5.252 查询与锁文档源](https://github.com/h2database/h2database/blob/version-2.5.252/h2/src/main/org/h2/res/help.csv) · [事务示例](https://github.com/h2database/h2database/blob/version-2.5.252/h2/src/test/org/h2/test/db/TestTransaction.java)

<a id="price-generation"></a>
## 两个价库都是第 1 版，切换时怎样避免混价？

[商城列表](../../docs/scenarios/catalog-sku-price-publication.md#price-generation)已经缓存 A=4900 分。切库前读到第 1 版，补查 B 时连到同版的新库，修复前实际返回 A=4900、B=7200 分。两库都没有发布过这一组合。

给版本行增加正数 BIGINT 字段 generation，在开放新库读取前由独立于备份的控制端分配唯一代次。普通发布只递增 revision。恢复或回切时若可能复用旧版号，先隔离流量、核对数据并换代次。无法保证唯一时先绕过缓存。旧库与新库若连代次也相同，本方案无法识别。

[列表读取](src/test/java/io/github/middlewarelab/caffeinebulk/PublishedPricePage.java)返回代次和版号。先读版本行，再按两者和 SKU 查缓存。缺项加锁时若代次已变，连命中项一起重试，第二次变化则停止。全命中时只保证初读时的版本，允许切换前已开始的请求返回完整旧页。

按上方 Maven 命令运行模块，检查 [sameRevisionOnReplacementDatabase](src/test/java/io/github/middlewarelab/caffeinebulk/PublishedPricePageTest.java)。2026-12-26 在 macOS 26.5 arm64 用 OpenJDK 25 的 javac --release 17 和 JUnit Console 1.12.2 两次执行全部 9 项，均通过。Caffeine 3.3.1 与两个真实 H2 2.5.252 内存库联调。测试按连接顺序从代次 10 切到 11，版号均为 1。

```text
cutover v1 partial A=6900 B=7200
cutover v1 full A=6900 B=7200
```

部分命中时在锁定前切库，全命中对照在读版本前切库。再次读取只开一次查版本的连接。未测试外部代次服务、路由故障、备份恢复或多实例收敛。

[Caffeine 批量读取](https://raw.githubusercontent.com/ben-manes/caffeine/v3.3.1/caffeine/src/main/java/com/github/benmanes/caffeine/cache/LoadingCache.java) · [H2 锁说明](https://raw.githubusercontent.com/h2database/h2database/version-2.5.252/h2/src/main/org/h2/res/help.csv) · [H2 事务测试](https://raw.githubusercontent.com/h2database/h2database/version-2.5.252/h2/src/test/org/h2/test/db/TestTransaction.java)

<a id="price-key"></a>
## 同一页 A 有价格，b 却消失了，能按未上架处理吗？

[商城列表](../../docs/scenarios/catalog-sku-price-publication.md#price-key)已缓存 A，数据库按忽略大小写的列匹配 b 并返回 B。旧版只拿库内编号构造键，实测请求 A、b 只得到 A=4900 分。单看 SQL 能查到 B，不能断定 b 没有报价。

在 [PublishedPricePage.prices](src/test/java/io/github/middlewarelab/caffeinebulk/PublishedPricePage.java) 内，把缺失编号绑定到 VALUES，再关联价格表。一条明细查询保留每个请求与回行的对应关系。即使同时传 B 和 b，也能定位拼写不一致的那一对。此时抛出 SQLException，加载器回滚，不向缓存交付本批结果。暂停展示该页，核对目录中的规范编号后重查。版本冲突仍按原逻辑整页重读一次。数据库和缓存比较规则已统一时，普通 IN 查询更简单。

2026-12-28，macOS 26.5 arm64、Corretto 21.0.5、Caffeine 3.3.1、H2 2.5.252。用 javac --release 17 和 JUnit Console 1.12.2 连跑三次，每次 10 项成功。可用上方 Maven 命令复现；也可把三个对应 JAR 分别命名为 caffeine.jar、h2.jar、junit.jar（Console Standalone），放入独立目录并把 d 指向该目录的绝对路径。在模块根目录执行：

~~~sh
out=$(mktemp -d)
javac --release 17 -cp "$d/*" -d "$out" $(find src -name '*.java')
java -jar "$d/junit.jar" execute --class-path "$out:$d/h2.jar:$d/caffeine.jar" --scan-class-path
~~~

[databaseAliasCannotSilentlyDropARequestedPrice](src/test/java/io/github/middlewarelab/caffeinebulk/PublishedPricePageTest.java) 在 H2 中将 SKU 改为 VARCHAR_IGNORECASE。A、b 部分命中和 B、b 同批均拒绝，纠正后重新查库，重复读结果一致。真正不存在的 UNKNOWN 仍无映射。输出如下。

~~~text
alias rejected; corrected A=4900 B=5200; replay stable; unknown absent
~~~

仅验证单进程版本化加载器。未测试 MySQL 排序规则、别名服务、执行计划或大表开销。文首普通批量示例仍要求精确键一致。

[Caffeine 批量契约](https://raw.githubusercontent.com/ben-manes/caffeine/v3.3.1/caffeine/src/main/java/com/github/benmanes/caffeine/cache/CacheLoader.java) · [H2 忽略大小写比较](https://raw.githubusercontent.com/h2database/h2database/version-2.5.252/h2/src/main/org/h2/value/ValueVarcharIgnoreCase.java) · [H2 字符列测试](https://raw.githubusercontent.com/h2database/h2database/version-2.5.252/h2/src/test/org/h2/test/scripts/datatypes/varchar.sql)
