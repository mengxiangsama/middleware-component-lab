# LMDB：原子切换仓库拣货端的本地价格版本

## 这个组件在项目中解决什么问题

仓库终端离线时仍需读最近一次完整的售后计价表。假设两件商品旧价分别是 1299 和 2099 分，新价分别是 1199 和 1899 分。若下载到第一件商品就覆盖当前价格，一张退货单可能读到一个新价、一个旧价。用 LMDB 把整份新价格和生效版本放进同一事务；同一笔读取也固定在一个快照。下载源与本地查询的分工是：上游提供完整版本，导入器校验后提交，查询端在一次读事务中先读版本再查商品。导入任务重试、乱序或并发时，另见[防止旧价回退](#offline-release)。

## 怎么使用

1. 编译 LMDB 的 C 库，指定本地可信数据库目录，打开环境并预设合适的映射空间。例子使用默认的同步写入行为，不使用 `MDB_NOSYNC`。
2. 以 `版本/SKU` 为键保存整数分。模拟导入失败时调用 `mdb_txn_abort`，保留旧版；成功时把两条记录和 `active` 指针一起 `mdb_txn_commit`。
3. 查询侧用 `mdb_txn_begin(..., MDB_RDONLY, ...)` 打开一个读事务，在同一事务里先取 `active`，再读取该版本下的所有 SKU。读完立即释放事务：长时间读事务会阻碍旧页复用。例子用 `MDB_NOTLS` 在一个线程中演示多个独立只读快照，不表示可无同步地跨线程复用一个事务。

在有 Git、C 编译器和 pthread 的 Linux 上，从仓库根目录运行：

```sh
git clone --depth 1 --branch LMDB_0.9.36 https://github.com/LMDB/lmdb.git /tmp/lmdb-0.9.36
sh labs/lmdb-warehouse-price-generation/verify.sh /tmp/lmdb-0.9.36
```

| 核对项 | 实测结果 |
| --- | --- |
| 写了新版本第一条后中止 | 当前仍为 v1；新版本第一条不存在 |
| 完成第二次导入，旧读事务还没释放 | 仍读 v1 的 1299、2099 分 |
| 提交后开启新事务 | 完整读取 v2 的 1199、1899 分 |
| 关闭并重开数据库 | 仍是完整 v2 |

2026-12-04 在 Debian 13 x86_64、GCC 14.2、LMDB 0.9.36 实测。例子没有连接网络发布源、没有模拟断电，也没有验证生产并发或容量。不要把该本地副本当作中心结算账本；生产导入还应校验版本、记录总数和校验和，为多版本保留与腾退单独制定策略。

参考：[LMDB GitHub 官方源码与样例](https://github.com/LMDB/lmdb/tree/LMDB_0.9.36/libraries/liblmdb) · [官方 API 说明](https://github.com/LMDB/lmdb/blob/LMDB_0.9.36/libraries/liblmdb/lmdb.h) · [LMDB 入门](http://www.lmdb.tech/doc/starting.html)

<a id="offline-release"></a>
## 终端断网后重新下载，旧价包最后抵达怎么办？

**已提交的完整版本不能被迟到的低版本覆盖。** 只用写事务可以避免半版可见，却不能判断哪个包更新。推荐在同一写事务内读取 `active`、按数值比较版号、写入完整数据并切换指针。在线页面和结算端的取舍见[价格发布](../../docs/scenarios/catalog-sku-price-publication.md#offline-release)。

### 在本机导入器接入

- 沿用 [verify.c](verify.c) 的环境和数据库句柄初始化。所有导入路径都要使用 [publish.h](publish.h) 中的 `publish(env, db, version, rows, count, &decision)`。本例固定一个目录、一种货币、两个必须出现且只出现一次的货号。上游必须提供同一来源、单调递增的完整版本，可以跳号。增量补丁不能这样跳过中间版。
- 先在输入边界验证版号为 1 至 4294967295、金额为非负整数分且能放入 `uint32_t`，再转换类型。两个 SKU 允许明确的零价。示例从已解析的 C 结构开始，名称为以空字符结尾的字符串。生产动态目录需要独立批准的货号集合，仅对行数不足以发现缺件。
- 返回码非零时忽略决策值。成功返回后，`ACTIVATED` 表示已经提交，`REPLAY` 表示同一当前版逐项相同，`STALE` 表示低版本。遇到 `CONFLICT` 或 `INVALID_PACKAGE` 暂停该包并核查，别按抵达时间选价。确需恢复旧价时，审批后用更高版号重发完整内容。
- 新版本明细用 `MDB_NOOVERWRITE`。若残留键导致 `MDB_KEYEXIST`，本次写入全部撤销。保留原库和残留键，核对来源后再导入新的完整版本。提交后应答丢失可重送，若期间已发布更新版本，重送只会得到旧版判定。读端仍需在同一读事务内查指针和明细。

### 怎么核对

从仓库根运行，依赖 Git、C 编译器和 pthread。命令只清理自己创建的临时目录。[脚本](verify.sh)先跑原快照回归，再在另一空目录中跑[双写者验证](verify_release.c)。

```sh
(
  set -eu
  stage=$(mktemp -d)
  trap 'rm -rf -- "$stage"' EXIT
  git clone -q --depth 1 --branch LMDB_0.9.36 https://github.com/LMDB/lmdb.git "$stage/lmdb"
  sh labs/lmdb-warehouse-price-generation/verify.sh "$stage/lmdb"
)
```

2026-12-24，macOS 26.5 arm64、Apple clang 21.0.0、LMDB 0.9.36（028f61b）。两次完整运行输出一致，另用 20 份独立目录重复执行新用例。

```text
LMDB 0.9.36: (Aug 6, 2026)
aborted import: active=v1, v2/SKU-A absent
same old read: v1=1299,2099; fresh read: v2=1199,1899
reopened database: v2=1199,1899
missing/duplicate blocked; v9 stale, v10 reordered replay, changed B conflict
v11 key collision: A rolled back, B preserved; active=v10 1199,1899
two writers v12/v13; reopened v13 1199,1899; late v12 refused
```

旧读事务一直看到 v9 的 1299 和 2099 分。v10 提交后，同版交换行序不重写，只有 B 改价也会判冲突。预置 v11 的 B 为 777 分，写入 A 后遇到 B 冲突，核实 A 不存在、B 未动、当前仍是 v10。随后 v12 与 v13 各在线程中提交，允许 v12 先成功或被拒绝，重开后必须为 v13。没有要求两种线程顺序都出现。

验收范围限于本地整版导入。没有验证真实下载、签发来源、断电、磁盘耗尽、历史清理或中心结算。原测试未覆盖丢失指针，见[非空库缺标记](#missing-active)。参考 [LMDB API](https://github.com/LMDB/lmdb/blob/LMDB_0.9.36/libraries/liblmdb/lmdb.h) 和[官方写入示例](https://github.com/LMDB/lmdb/blob/LMDB_0.9.36/libraries/liblmdb/mtest.c)。

<a id="missing-active"></a>
## 终端明细还在，生效价版丢了，可以按新库导入吗？

[离线仓库计价](../../docs/scenarios/catalog-sku-price-publication.md#missing-active)在 v13 生效后丢失 `active`。旧逻辑把找不到指针当成版本 0，一个本机从没存过的 v8 因而可以生效。即使每条记录都禁止覆盖，也挡不住写入此前不存在的键。

**建议怎么用？** 价表使用专用数据库。在[导入器](publish.h)同一写事务内，读不到 active 才调用 [mdb_stat](https://github.com/LMDB/lmdb/blob/LMDB_0.9.36/libraries/liblmdb/mdb.c)。只有 `ms_entries == 0` 才允许初始化。非空且缺标记时返回 `MDB_NOTFOUND` 并中止写入，不使用决策值。该返回码也可能来自同版缺少明细，排查时分别核对指针和明细。

- 拒绝新增计价和自动导入，保留现场。不能以最高键、最后收到的包或任一完整旧版推断批准版本。
- 暂停其他写入，取得独立可信的当前批次和全量价格。固定双货号的[恢复演练](verify_release.c)用已知 v13 清单，在写事务内核对指针仍缺失及两项价格，才用 `MDB_NOOVERWRITE` 写回指针。无批准依据或金额不符就停止。此处是测试夹具，不提供自动修库工具。
- 重开后先复核同版和迟到包，再恢复正常发布。若整库清空或连同指针一起回档，只看本地条数无法识别，仍需独立的版本下限。混有其他业务键的库不能套用空库判断。

### 运行与结果

2026-12-24，macOS 26.5 arm64、Apple clang 21.0.0、LMDB 0.9.36（官方标签 028f61b）。按上方步骤获取源码，从仓库根执行 `sh labs/lmdb-warehouse-price-generation/verify.sh /path/to/lmdb`。旧代码对照实测 v8 生效而 v13 明细仍在。修复后两次独立运行均输出以下结果。

```text
missing active: v8 and v14 blocked; v13 rows intact
verified repair: reopened v13, v8 stale, v13 replay, v14 activated
```

首次空库导入、写冲突回滚、双线程发布和快照回归通过。仅在临时库主动删除一个键，未模拟掉电、磁盘损坏或真实审批服务。

<a id="restored-quote"></a>

## 完整旧备份恢复后，如何避免退货单引用错误价版？

**适合要求本单精确匹配批准版本的终端。** 正常导入会拒绝低版本，但恢复的旧库连最高版本记录也回退了。每次开单都在读事务中核对独立依据，代价是缺少有效批准时必须暂停计价。若只需展示本地最后快照，沿用页首读法。[比较适用条件](../../docs/scenarios/catalog-sku-price-publication.md#restored-quote)

1. 调用方先从不随终端回档的可信来源取得本单批准清单，确认门店、币种、规则与有效期。示例 `struct approval` 只存版号与 SKU-A、SKU-B 的整数分。清单和本地数据一起回退时无法识别。
2. 在退货服务开启只读事务，把同一事务传给 [approved_for_quote](publish.h)。仅当返回码为 0 且 `matches == 1` 时，才在该事务中读出两项价格并复制到单据。返回码非零先排查存储错误，缺行不当零元。关闭事务后不要复用结果授权下一单。
3. 本地落后时暂停旧任务，取独立核准的完整包调用 `publish`。相同包重放不改数据。若本地更高或同版异价，保持停用并核对批准依据，不能靠强制降版恢复。写事务提交后要新开读事务，旧读者仍持有原快照。该检查只控制计价，不阻止下载和导入。

按[源码与构建步骤](#offline-release)准备 Git、C 编译器、pthread 和 LMDB 0.9.36。在仓库根运行 [verify.sh](verify.sh)，传入 LMDB 源码根目录，核对下列三行。

```sh
sh labs/lmdb-warehouse-price-generation/verify.sh /path/to/lmdb
```

```text
restored v9: same prices as v14, blocked before and during refresh
reopened v14: approved 1299,2099; missing approval, wrong B and unapproved v15 blocked
approved v15 with missing SKU-B: MDB_NOTFOUND, no quote
```

2026-12-25，macOS 26.5 arm64、Apple clang 21.0.0、LMDB 0.9.36（028f61b）。[恢复实验](verify_release.c)用 [mdb_env_copy](https://github.com/LMDB/lmdb/blob/LMDB_0.9.36/libraries/liblmdb/lmdb.h) 将 v9 复制到空目录，原库推进到 v14 后单独打开副本。两版同为 1299、2099 分，副本仍拒绝 v14 的计价请求。补发 v14 后旧读事务仍被拒，重开后批准清单匹配通过。另验无批准、B 差一分、已导入 v15 却只批准 v14、批准 v15 后缺 B 均停用。两次运行含原快照、竞争写入及缺指针回归。未验证真实审批、动态货号、设备掉电或中心退款。

<a id="map-full"></a>

## 离线价包导入撞到映射上限，扩容后能重发吗？

可以。针对[单进程退货终端](../../docs/scenarios/catalog-sku-price-publication.md#map-full)，保留经核准的整包，在导入任务边界做一次受控重试。映射限制与磁盘剩余空间分别检查。

1. [publish](publish.h) 写入返回 `MDB_MAP_FULL` 时已中止该写事务。返回码非零时忽略业务决策，禁止将失败包标为已装。新单在独立读事务调用 `approved_for_quote`，要求版号和两项金额都匹配。
2. 暂停接单和导入，等本进程所有读写事务结束，释放对映射内数据的引用。确认地址空间和磁盘预算后调用 `mdb_env_set_mapsize`，检查返回码。扩容或重试再失败就停下告警，保留原包与版本供核查。
3. 重走完整发布事务，不从某一行续写。提交成功才确认生效。回执丢失可再发，同版同价返回 REPLAY。新开读事务核价后放行。预计持续增长时提前规划容量和历史保留策略。

从页首获取 LMDB 0.9.36 源码，准备 C 编译器和 pthread。在仓库根运行 `sh labs/lmdb-warehouse-price-generation/verify.sh /path/to/lmdb`。[容量测试](verify_capacity.c) 在独立目录把映射设为 256 KiB，保留连续批次直至真实写满，再扩至 4 MiB。核对以下两行，首次失败版号随页大小等条件变化。

```text
MDB_MAP_FULL v695: v694 intact, both new rows absent, new quote blocked
4 MiB: activated once, replay, reopened v695 approved
```

2026-12-26，macOS 26.5 arm64、Apple clang 21.0.0、LMDB 0.9.36（028f61b），两次独立运行一致。旧快照、竞争发布、缺指针与回档回归通过。未验多进程映射同步、磁盘耗尽或断电。参见[映射调整前提](https://github.com/LMDB/lmdb/blob/LMDB_0.9.36/libraries/liblmdb/lmdb.h)和[官方事务示例](https://github.com/LMDB/lmdb/blob/LMDB_0.9.36/libraries/liblmdb/mtest.c)。

<a id="map-resized"></a>
## 退货计价遇到 MDB_MAP_RESIZED 怎么恢复？

**解决什么业务问题？** 仓库导入进程扩容并写过原映射边界后，一直开着旧环境的另一个进程可能无法开始读事务。不能把读失败当作免费，也不能继续使用上次退款价。

**建议怎么使用？** 能预估增长时先预留足够映射。需要在线跟随扩容时，参考[独占读进程的 quote](verify_resize.c)。只适用于可信本机共享目录、有独立批准清单且能排空本进程事务的情况。

1. 读端开启事务返回 MDB_MAP_RESIZED 时停止使用旧结果。确保本进程没有任何活动事务或借用的映射数据。多线程环境需要阻止新事务进入并等待已有事务结束，本例单线程，无此协调实现。
2. 调用 mdb_env_set_mapsize(env, 0) 采用已提交的映射大小，重新开始一次读事务。再次失败则停单告警，检查空间和导入进度，不循环扩容。写端报 MDB_MAP_FULL 时用[整包重试](#map-full)。
3. 在新事务内调用 [approved_for_quote](publish.h) 比对生效版本和两个 SKU 的整数分。调用方仅在返回码为零且 allowed 为真时放行。重复核价只读，实际退款另做业务单号去重。

按页首命令获取 LMDB 0.9.36 源码，准备 C 编译器、pthread 和 POSIX 进程支持。从仓库根执行并核对末两行。

~~~sh
sh labs/lmdb-warehouse-price-generation/verify.sh /tmp/lmdb-0.9.36
~~~

~~~text
reader: MDB_MAP_RESIZED, adopted map, v1 blocked
v3000: 3000+3100 approved, one-cent mismatch blocked
~~~

2026-12-31，macOS 26.5 arm64、Apple clang 21.0.0、LMDB 0.9.36（028f61b）。两个独立临时库结果相同。父进程在 256 KiB 映射下拒绝提前使用 v3000。子进程独立打开环境，扩到 4 MiB 并提交至 v3000。父进程实际收到映射变化错误，重新映射后拒绝 v1，允许新版 3000 和 3100 分，拒绝第二件多一分的清单。未验并发多写者扩容、断电或上游审批。参考 [LMDB 映射接口](https://github.com/LMDB/lmdb/blob/LMDB_0.9.36/libraries/liblmdb/lmdb.h)和[事务示例](https://github.com/LMDB/lmdb/blob/LMDB_0.9.36/libraries/liblmdb/mtest.c)。
