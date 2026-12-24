# Meilisearch 商品关键词搜索与库存过滤

## 适用场景

商品页需要同时按名称搜索、按类目和库存筛选，并在相关商品中显示价格顺序。商品应用负责整理 SKU、名称、类目、库存状态和价格。Meilisearch 索引这些字段，通过一个 HTTP 请求返回匹配结果。本地脚本模拟商品导入与查询，使用五条 JSON 样本。

## 接入步骤

1. 创建 `products` 索引，以稳定的 SKU 字段 `id` 为主键。用 `PATCH /indexes/products/settings` 设置 `searchableAttributes: ["title"]`、`filterableAttributes: ["category", "in_stock"]` 和 `sortableAttributes: ["price_cents"]`。`in_stock` 使用 JSON 布尔值，价格用整数分。
2. 通过 `POST /indexes/products/documents` 批量写入商品。建索引、改设置和写文档都返回 HTTP 202 与 `taskUid`。后续步骤开始前，用 `GET /tasks/{taskUid}` 等待上一项变成 `succeeded`。出现 `failed` 时检查任务的 `error`。
3. 查询应用向 `POST /indexes/products/search` 发送以下请求。需要反向价格顺序时把 `asc` 改为 `desc`。默认排名规则中，相关性也会影响排序，若要求所有命中严格按价格排列，先看[错拼商品对照](#strict-price-order)。

```json
{
  "q": "keyboard",
  "filter": "category = \"keyboards\" AND in_stock = true",
  "sort": ["price_cents:asc"],
  "attributesToRetrieve": ["id", "price_cents"]
}
```

4. 库存变化时，使用 `PUT /indexes/products/documents` 按主键更新已有文档中变化的字段，等待任务成功后再查询。搜索页使用索引里的库存快照，下单时仍需到业务库存校验可售数量。

## 本地验证

准备 Python 3.9+ 和 [Meilisearch v1.58.0](https://github.com/meilisearch/meilisearch/releases/tag/v1.58.0) 中对应平台的社区版二进制。给下载的文件添加执行权限。在仓库根目录运行下面的命令，或将 `meilisearch` 加入 `PATH` 后省略 `--meilisearch`。

```sh
python3 labs/meilisearch-storefront/verify.py --meilisearch /absolute/path/to/meilisearch
```

实验使用 Python 标准库，并在回环地址启动一个独立的 Meilisearch 进程。脚本生成本次实例所用的临时密钥，退出后关闭进程并清理数据目录。业务环境应分别给商品写入端和查询端使用各自权限的密钥。

| 步骤 | 核对结果 |
| --- | --- |
| 初始化 | 建索引、更新设置和批量导入的任务均为 `succeeded`。 |
| 只搜关键词 | 四条商品命中，包括缺货键盘 `kb-clearance` 和配件 `cover`。 |
| 加类目和库存过滤并切换排序方向 | 只返回 `kb-compact` 与 `kb-pro`。低价优先时前者在前，高价优先时后者在前。 |
| 更新库存 | 将 `kb-compact` 更新为缺货，任务成功后重新搜索，只返回 `kb-pro`。 |

## 实测记录

2026-11-24 在 macOS 26.5 ARM64 和 Python 3.13.7 上，使用官方社区版 Meilisearch 1.58.0 的 Apple Silicon 二进制执行上述命令，校验了发布页的 SHA-256。四个任务都成功。升序返回 `kb-compact`（8900 分）和 `kb-pro`（14900 分），降序反转，库存更新后只返回 `kb-pro`。实验限于单实例的本地商品数据，未接入实际商品数据库或下单链路。

## 官方资料

- [电商搜索示例](https://www.meilisearch.com/docs/resources/demos/ecommerce) · [过滤条件](https://www.meilisearch.com/docs/capabilities/filtering_sorting_faceting/getting_started) · [查询排序](https://www.meilisearch.com/docs/capabilities/filtering_sorting_faceting/how_to/sort_results)
- [POST 搜索](https://www.meilisearch.com/docs/reference/api/search/search-with-post) · [查询异步任务](https://www.meilisearch.com/docs/reference/api/async-task-management/get-task) · [局部更新文档](https://www.meilisearch.com/docs/reference/api/documents/add-or-update-documents)
- [Meilisearch 组件索引](../../docs/components/search-cache.md#meilisearch)

<a id="mysql-title-projection"></a>

## 搜索任务提交后失败或回执没写，不能用旧改名把删除商品搜回来

**解决什么问题？** 商品 101 改名为 `compact adapter` 后又删除。旧改名信号晚到，若把信号里的旧完整文档覆盖到搜索索引，会复活已经删除的商品。另一方面，Meilisearch 的 HTTP 202 表示入队，不等于写索引完成。

**怎么用？** MySQL 是商品标题权威源。按稳定 SKU 保存最后版本和要发布的完整标题，删除留带版本的标记。使每条变化提交后自然变成“源版本大于索引已确认版本”。单发布者扫描或被按 SKU 的信号唤醒，从 MySQL 重读当前事实再送 Meilisearch；等任务 `succeeded` 才记录**实际提交**的版本。任务失败、结果未知、写进度失败时保留差额，下一次重读同一 SKU 扫尾。不消费旧消息自带的标题或删除标记。若目录本身在单机 SQLite，原有同事务 FTS5 方案不需要处理远端进度。

1. 商品管理入口使用[表结构](mysql-projection.sql)和[事务与回放](verify_mysql_projection.py)。示例已经有可信逐 SKU 单调版本。重放同版本同值保持原态，内容不同或旧版不覆盖。显式、较新版本才恢复商品。
2. 同一个串行发布者从差额队列逐 SKU 推送完整标题（POST 替换文档）或删文档。实际商品索引若还有价格和类目，替换时要提交完整投影，不要用只有标题的示例覆盖其他字段。
3. 按[异步任务状态文档](https://www.meilisearch.com/docs/capabilities/indexing/tasks_and_batches/async_operations)区分 202 与任务成功；无成功确认时勿推进进度。也不能用新读取的源版本冒充本次提交版本。运营验收需同时对照源版本、进度和实际搜索结果。删除标记保留多久取决于重放与回灌能力；本例不清理标记。

```sh
sh labs/meilisearch-storefront/verify-mysql-projection.sh
```

运行要求：非 root Linux x86_64、Python 3/pip、curl 与 dpkg-deb，首次下载固定版 Meilisearch 大约 341 MiB。[运行脚本](verify-mysql-projection.sh) · [Meilisearch 1.58.0 发行页](https://github.com/meilisearch/meilisearch/releases/tag/v1.58.0) · [原搜索、过滤、排序回归](verify.py)。

2026-12-16，北京时间，OpenAI 托管 Debian 13，CPython 3.12.16/PyMySQL 1.1.2；MySQL 8.0.46（回环 TLS）与 Meilisearch 1.58.0（回环 HTTP）。真实缺主键任务入队后失败，进度不动。另一次改名任务成功后，在写进度前注入失败且删除已提交；新连接按差额补扫执行最新删除，`adapter=[]`、`charger=[sku102]`。旧改名不复活，显式升版后 `lamp=[sku101]`。未验证实际服务进程崩溃、HTTP 回包丢失、未知任务还在执行时的乱序、多发布者、CDC、生产索引、全量重建及性能；本例不是跨组件原子提交，索引有短暂滞后。

<a id="mysql-title-worker-crash"></a>

## 索引发布进程被强停，怎么接着更新商品搜索？

**解决什么问题？** Meilisearch 已把改名写入索引，但发布进程还没把应用进度写进 MySQL 就退出。重启不能只靠内存队列，也不能把已经被删除的商品用旧标题再写回来。

**怎么用？** 保持一个串行索引发布入口。商品写入服务提交 SKU 当前版本或带版本的删除标记；新进程扫描 MySQL 源版本大于已应用版本的差额，重新读当前事实再发任务。确认该任务 `succeeded` 后，才记录实际提交的版本。已确认的 SKU 不发新任务。源索引若都在同一 SQLite 库，可以考虑本地事务内维护 FTS，不需远端写入进度。

- 使用上节表结构和现有 [reconcile](verify_mysql_projection.py)。固定 SKU 主键，全量替换同一文档；已被删除就按主键删，不重发旧消息正文。搜索页允许这段短暂滞后，下单仍应向权威库存和商品接口核对。切换进程前确认旧写入者已经退出；可能还有结果未知的旧 HTTP 请求时，**不能仅凭进程退出就断定旧任务已完成**。本例注入点限定任务成功后，未覆盖结果未知、并行写入或无隔离接管。
- [强停验收脚本](verify_projection_crash.py) 用独立进程只执行一个 SKU；测试父进程通过真实搜索和 MySQL 校验状态后送 SIGKILL，再启动新进程走同一事务。测试凭据只通过一次性进程管道传递，不用命令行参数。

```sh
sh labs/meilisearch-storefront/verify-mysql-projection.sh --worker-crash
sh labs/meilisearch-storefront/verify-mysql-projection.sh
```

依赖与固定包见上节。[任务状态](https://www.meilisearch.com/docs/reference/api/async-task-management/get-task) · [任务清单](https://www.meilisearch.com/docs/reference/api/async-task-management/list-tasks)。

| 2026-12-21 OpenAI 托管 Linux x86_64，Meilisearch 1.58.0 + MySQL 8.0.46，CPython 3.12.16/PyMySQL 1.1.2 | 可复核结果 |
| --- | --- |
| v2 改名任务已成功、进度仍 v1 时强停 | 新进程重读并替换同一个 SKU，搜索仍仅一条 v2，进度推进到 v2 |
| v3 任务成功后，源端写入 v4 删除，进度未写时强停 | 新进程只增加一个删除任务，进度到 v4；旧标题不再命中，另一个商品仍可搜到 |
| v5 任务和进度均成功后强停 | 新进程判定无需更新，Meilisearch 任务总数不变，搜索仍为 v5 |

未停止数据库或搜索服务，不是断电、跨机器接管、真实 HTTP 回包遗失或生产 CDC 验证。

<a id="strict-price-order"></a>
## 点了低价优先，为什么 39 元的键盘还排在 149 元后面？

[站内商品搜索](../../docs/scenarios/product-title-search.md#strict-price-order)中，用户搜 `keyboard`。低价款标题是 `Keyboars Mini`，可以容错命中。另两款准确匹配，均为 149 元。默认排名中 `typo` 在 `sort` 之前。即使请求传了升序，也会先排准确匹配的两款。

**建议怎么用？** 若运营要求准确匹配优先，保留默认规则并明确页面文案。若用户主动选择按价格排列，应在索引配置中把 `sort` 提到首位，保留其余规则相对顺序。代价是错拼命中的低价款也会排在精准匹配前面。

1. 在建索引阶段读取 `GET /indexes/products/settings`，保留原配置。将整数分字段 price_cents 和稳定唯一的 id 加入 sortableAttributes。示例用小写 ASCII 货号，所有候选都有价格。
2. 通过 `PATCH /indexes/products/settings` 更新 rankingRules。索引配置影响共享该索引的查询，不要随用户点击反复改配置。每步等待任务 succeeded，失败时核对任务错误和当前设置，再决定回退或重试。
3. 列表接口沿用上面的类目与库存过滤，在请求中传 `"sort": ["price_cents:asc", "id:asc"]`。降序只改第一个方向。同价按货号区分。若要求调价后仍按首屏快照续页，另看[固定读者方案](../../docs/scenarios/product-title-search.md#lucene-pages)。

### 验收与恢复

在仓库根执行以下命令。脚本复用[独立服务和库存更新](verify.py)，再执行[冲突排序与回退断言](verify_price_sort.py)。这里只回退排名规则，所有测试数据和实例在退出时清理。

```sh
python3 -B labs/meilisearch-storefront/verify_price_sort.py --meilisearch /absolute/path/to/meilisearch
```

2026-12-24，macOS 26.5 arm64、CPython 3.13.7、Meilisearch 社区版 1.58.0，两个独立回环实例均得到以下结果，单位为分。

```text
default asc: [('kb-basic', 14900), ('kb-pro', 14900), ('kb-budget', 3900)]
price first asc: [('kb-budget', 3900), ('kb-basic', 14900), ('kb-pro', 14900)]
price first desc: [('kb-basic', 14900), ('kb-pro', 14900), ('kb-budget', 3900)]
unchanged index pages: [('kb-budget', 3900), ('kb-basic', 14900), ('kb-pro', 14900)]
ranking restored: [('kb-basic', 14900), ('kb-pro', 14900), ('kb-budget', 3900)]
```

同一批商品未变时，两页拼接与整页一致。恢复原排名规则并等待任务成功后，低价错拼款再次排最后。未验证并发改价、缺价、跨节点发布或真实库存同步。

[排序示例](https://www.meilisearch.com/docs/learn/filtering_and_sorting/sort_search_results) · [排名规则](https://www.meilisearch.com/docs/learn/relevancy/ranking_rules) · [版本源码](https://raw.githubusercontent.com/meilisearch/meilisearch/v1.58.0/crates/milli/src/criterion.rs)
