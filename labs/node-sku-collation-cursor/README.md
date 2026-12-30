# Node.js Intl.Collator：自然顺序分页不能漏掉同排位的 SKU

**解决什么问题：** 仓库按自然顺序看 SKU，希望 2 排在 10 前。但数字排序可把 `SKU-42` 与 `SKU-000042` 视为同一排位。下一页如果只筛选“排序值严格大于上一条”，可能跳过另一个真实 SKU。

**怎么使用：** `Intl.Collator("zh-CN", { numeric: true })` 仅提供显示主排序，另用原始唯一 ID 做二级全序。列表排序和游标筛选必须用同一个比较规则，游标保留唯一 ID，不按 `compare()==0` 去重。本例 ID 范围是 ASCII 字符，二级比较直接用 JS 字符串顺序；不要假定和其他数据库排序规则相同。若数据由服务端分页排序，比较规则要在那里一致，并避免 locale 或 ICU 版本更换后沿用旧游标。

```sh
node labs/node-sku-collation-cursor/verify.mjs
```

无需第三方依赖。2026-12-08 原版验证，真实 Node.js 24.22.3 / Linux，用固定合成清单核对第一页为 2、10、000042；只用自然排序游标时第二页只有 103；补唯一 ID 比较后第二页为 42、103，两页覆盖全部且不重。这只验证单机静态列表、指定 locale 和实际 ICU，未验证并发写入、数据库索引或真实看板。

[ECMAScript Intl.Collator](https://tc39.es/ecma402/#sec-intl.collator) · [Node.js ICU](https://nodejs.org/docs/latest-v24.x/api/intl.html) · [上游排序器测试目录](https://github.com/tc39/test262/tree/main/test/intl402/Collator)

<a id="http-pages"></a>

## 在两页之间插入 SKU-3，怎样发现旧游标已经不能继续？

[仓库清单](../../docs/scenarios/sku-catalog-pagination.md)首次读取 SKU-2、SKU-10、SKU-000042。此时新增 SKU-3，它排在游标之前。只按原始编号和自然顺序继续，仍然只会看到 SKU-42、SKU-103。

1. 在[服务端模块](catalog.mjs)用 new Catalog(ids) 建表，接收的是完整编号数组，编号格式为 SKU- 加 ASCII 数字。排序后以完整编号建立位置索引，代价是额外的线性内存。每页三个编号。发布新集合调用 publish(ids)。
2. 在[回环接口](verify.mjs)中把 URLSearchParams 交给 page。返回的状态码和 JSON 必须一起处理。首请求 GET /skus，续页把 next 交给 URLSearchParams 构造查询串。409 时整次重来，400 时先修正参数。当前仅一份内存版本，重启后旧游标失效。
3. 从仓库根运行 node labs/node-sku-collation-cursor/verify.mjs。需要支持 zh-CN 的 Node.js 22.16.0，使用临时回环端口。2026-12-28，macOS 26.5 arm64、ICU 77.1，三次均得到以下输出。

    node=v22.16.0 icu=77.1 locale=zh-CN
    visible_equal_but_ids_distinct=true page1=SKU-2,SKU-10,SKU-000042
    broken_page2=SKU-103 fixed_page2=SKU-42,SKU-103
    HTTP same=5 replay=stable invalid=400 changed=409 restart=6 rollback=409 empty=0

测试先按完整编号核对两页，重发同一清单和拒绝错误结构、空编号及重复编号后重放第二页。切换清单后重读六个编号，恢复旧内容后再次拒绝最初游标。输入为合成数据，未验真实仓库同步、并发发布者或跨环境 ICU 升级。

[Node ICU 支持](https://raw.githubusercontent.com/nodejs/node/v22.16.0/doc/api/intl.md) · [HTTP 示例](https://raw.githubusercontent.com/nodejs/node/v22.16.0/doc/api/http.md) · [服务端关闭测试](https://raw.githubusercontent.com/nodejs/node/v22.16.0/test/parallel/test-http-server-close-all.js) · [ECMA-402](https://tc39.es/ecma402/)

<a id="previous"></a>
## 盘点中换了一次清单，怎样让两批人各读各的？

[盘点清单](../../docs/scenarios/sku-catalog-pagination.md#previous)原有 7 个编号。第一页末尾是 SKU-000042。新清单删除它和 SKU-42，新增 SKU-3。按新版继续会丢失原任务的 SKU-42。若允许读取上一版，在单个仓库和固定筛选范围内复用一个 [Catalog](catalog.mjs)。

~~~js
const catalog = new Catalog(ids, { keepPrevious: true });
catalog.publish(updatedIds); // 数据源提交完整新清单后调用
const [status, body] = catalog.page(url.searchParams); // 已鉴权的查询接口
~~~

- 首次不传参数。续页只回传原 next，服务端先选版本再找编号。失败重试替换同一页，旧页不会续到新版。找不到该版中的编号返回 400，检查游标来源。
- 仅在不同的合法清单发布成功时轮换。乱序重发、重复编号导致的发布失败都不会挤掉旧版。A → B → A 时，最后的 A 是新版本，最初 A 已被移出索引。收到 409 要从头读，避免拼接。
- 常驻数据为当前及上一版，发布时还要给候选清单留内存。回收指解除引用，不保证立即释放内存。只设置 keepPrevious 时没有时间上限，长期不更新时旧编号仍可见。需要期限时用[限时续读](#expiry)。若要求即时撤回，用默认模式。多次快速换版仍可能打断盘点，多实例和持久快照需另行设计。

无需安装依赖。从仓库根执行[保留模式测试](verify-retained.mjs)及[默认模式回归](verify.mjs)。

~~~sh
node labs/node-sku-collation-cursor/verify-retained.mjs
node labs/node-sku-collation-cursor/verify.mjs
~~~

2026-12-29，macOS 26.5 arm64、Node.js 22.16.0、ICU 77.1。两轮使用本机随机端口，逐项断言旧版三页和新版两页，并发请求各自第二页。切回后再发布空清单，验证 B 也被回收。默认模式仍在首次换版时返回 409。未测多写者和真实盘点设备。

~~~text
HTTP retained=7 current=6 replay=stable wrong_anchor=400
HTTP A->B->A evicted_A=409 retained_B=6 new_A=true empty=0 evicted_B=409
HTTP same=5 replay=stable invalid=400 changed=409 restart=6 rollback=409 empty=0
~~~

<a id="expiry"></a>
## 只允许在换版后短时间读旧页，如何防止重试续期？

[SKU 盘点](../../docs/scenarios/sku-catalog-pagination.md#expiry)允许旧任务短暂读完原版，但即使没有第三版也必须停止提供过期编号。单进程内每个授权范围复用一个 [Catalog](catalog.mjs)。用以下配置替换上节的构造调用，2 秒仅为测试值。

~~~js
const catalog = new Catalog(ids, { keepPrevious: true, previousTtlMs: 2000 });
~~~

- 时限单位为毫秒，只接受正安全整数。立即撤回时关闭 keepPrevious。省略 previousTtlMs 则沿用上一节的按版本数回收。
- 仅不同的合法清单发布成功时，用进程高精度相对时间设置上一版的截止点。同内容乱序重发、非法发布、反复读页都不延后截止点。若提前再次换版，最早版本立即失效。
- 每次查询先检查截止点，到期解除旧引用，旧游标返回 409。空闲时不主动清内存。该判断以服务端处理请求的时刻为准。重启后旧游标不能继续，按最新清单重新分页。未验多节点、主机休眠计时或客户端缓存撤回。

无需安装依赖。从仓库根运行[限时测试](verify-expiry.mjs)，并回归上节的两种模式。

~~~sh
node labs/node-sku-collation-cursor/verify-expiry.mjs
node labs/node-sku-collation-cursor/verify-retained.mjs
node labs/node-sku-collation-cursor/verify.mjs
~~~

2026-12-29，macOS 26.5 arm64、Node.js 22.16.0、ICU 77.1。两轮使用[回环 HTTP 服务](loopback.mjs)和真实计时。换版后等待 1100 毫秒，重发、拒绝坏清单并各读一次新旧页。再等 1050 毫秒，确认实际经过至少 2 秒后重试。两轮输出均为

~~~text
HTTP old=SKU-4 current=SKU-5 replay_no_extension=true expired=409 restart=current
HTTP fresh_window=true old_cursor_revived=false second_change=409
~~~

内容切回后最早游标仍失效，再发布空清单验证提前回收。定时等待可能受调度影响，测试不保证精确到毫秒的响应时间。

[Node.js 相对计时示例](https://raw.githubusercontent.com/nodejs/node/v22.16.0/doc/api/process.md) · [定时等待](https://raw.githubusercontent.com/nodejs/node/v22.16.0/doc/api/timers.md)

<a id="stored"></a>
## 查询进程重启后，盘点员怎样从下一页接着读？

**解决什么业务问题？** 同一清单在进程重启后应接受原游标，同时避免数据库字典序把 SKU-10 放到 SKU-2 前。自然顺序相同的两个编号也要各出现一次。

**建议怎么使用？** 单机、低频全量发布、允许清单换版后重新盘点时采用 [stored.mjs](stored.mjs)。只保存当前版本。每个已授权仓库和筛选范围使用独立本地文件，先完成首次发布再开放读请求。仅单进程且能接受重启重读时用内存版，省去写盘和锁等待。

在清单发布任务中用可写连接，在查询服务用同一文件的只读连接。以下片段在实验目录的 ES 模块内使用，file 为服务端选定路径，ids 是完整编号数组，params 为请求的 URLSearchParams。

~~~js
import { DatabaseSync } from 'node:sqlite';
import { publish, page } from './stored.mjs';

const writer = new DatabaseSync(file);
try { publish(writer, ids); } finally { writer.close(); }

const reader = new DatabaseSync(file, { readOnly: true });
try {
  const [status, body] = page(reader, params);
  console.log(status, body);
} finally { reader.close(); }
~~~

- 发布时复用 [sortedIds](catalog.mjs) 校验、排序，再用 [BEGIN IMMEDIATE](https://sqlite.org/lang_transaction.html) 整批替换版本和行号。重发同一集合保留版本，写失败整体回滚。遇锁忙时有限退避后重试整个操作，单发布者须保证先后顺序。全量排序和重写适合中小清单。
- 查询在同一读事务核对版本、用 after 原编号查行号、按行号取四行返回前三行。第四行只用于判断是否有下一页。原样传回 next，重试替换原页。400 检查游标，409 丢弃旧页从头读。实物扫码记录另存。数据库备份回退可能复活旧游标，恢复时应另发新版本。
- 从仓库根运行 `node labs/node-sku-collation-cursor/verify-stored.mjs`。无需第三方依赖。该版本的 [node:sqlite](https://github.com/nodejs/node/blob/v22.16.0/doc/api/sqlite.md) 仍为实验性同步 API，耗时操作会阻塞事件循环。

2026-12-31，macOS 26.5 arm64、Node.js 22.16.0、ICU 77.1、SQLite 3.49.1。[测试](verify-stored.mjs)每页启动新的回环 HTTP 查询进程，使用同一临时文件库。两轮输出一致：

~~~text
HTTP restart: SKU-2 SKU-10 SKU-000042 | SKU-42 SKU-73
rollback=old pages intact changed=409 restored=409 new=6 empty=0
~~~

实测文本排序首页与期望不同。第三行触发写失败后原两页不变。新增 SKU-3 后重读六行，随后恢复原集合也不接受最早游标。另验重复编号、残缺游标、未知编号与空表。未测跨主机、并发发布、机器断电或真实盘点终端。

<a id="ordered-publish"></a>
## SKU 同一批次两份清单冲突，锁忙重试会覆盖新数据吗？

**解决什么业务问题？** 第 12 批写入期间，第 11 批抢锁失败。重试时须保留第 12 批。第 14 批即使内容相同，也要拒绝随后到达的第 13 批，同时让仓管员沿原游标继续读。

**建议怎么使用？** 在导入端以 [publishBatch](stored.mjs) 替代单发布者的 publish。沿用[同机连接和查询方式](#stored)，使用独立新库。所有写者统一版本、排序规则与授权范围。原单发布者库须停旧写、按可信全量和批号重建再切换，旧代码无法识别新约束。当前实现拒绝在已有清单的库上混用两种入口。

~~~js
import { publishBatch } from './stored.mjs';
const result = publishBatch(writer, 12, ['SKU-1', 'SKU-2', 'SKU-3', 'SKU-4', 'SKU-6']);
~~~

- 批号为来源分配的正安全整数。只收全量，因此允许跳号。写端在 [BEGIN IMMEDIATE](https://sqlite.org/lang_transaction.html) 取得写锁后读取 source_batch。小于当前批号返回 stale，停止重试。同批同集合返回 replay，同批不同集合返回 conflict，保留当前清单并隔离来件复核。只比对最新批次，不留历史回执。
- 较新批次内容相同返回 advanced，仅推进批号。内容变化返回 published，批号、清单与游标版本一起提交。查询仍走 page，409 时从头读。用 `SELECT revision FROM source_batch` 与 `SELECT id FROM sku ORDER BY pos` 在同一读事务内核对。
- [SQLITE_BUSY](https://sqlite.org/rescode.html#busy) 时在事务外有限退避，原批号原清单重试整个调用。失去回执也按原批重试，若已 stale 只能确认有更新批次。写失败先处理故障，不要改大批号强行重发。

从仓库根运行 `node labs/node-sku-collation-cursor/verify-publish.mjs`。沿用内置实验性 node:sqlite，无第三方包。2026-12-31，macOS 26.5 arm64、Node.js 22.16.0、ICU 77.1、SQLite 3.49.1。[验证脚本](verify-publish.mjs)两轮输出一致：

~~~text
11=busy 12=published retry11=stale 12=replay/conflict
14=advanced 13=stale tail=SKU-4,SKU-6 rollback=14 retry=15 empty=16
~~~

临时触发器在第 12 批写首行时启动独立进程争写。第 15 批第二行故意失败后，数据库仍为第 14 批，原游标可读。解除故障重试成功，切回旧内容也不恢复早期游标。第 16 批空清单抵挡旧批次重放。未验证多机、持续争锁、上游批号可信度或备份回退。
