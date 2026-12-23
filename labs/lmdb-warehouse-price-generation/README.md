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

验收范围限于本地整版导入。没有验证真实下载、签发来源、断电、磁盘耗尽、历史清理或中心结算。新库没有 `active` 时按首次导入处理，无法凭本地数据识别整库回退或指针丢失。参考 [LMDB API](https://github.com/LMDB/lmdb/blob/LMDB_0.9.36/libraries/liblmdb/lmdb.h) 和[官方写入示例](https://github.com/LMDB/lmdb/blob/LMDB_0.9.36/libraries/liblmdb/mtest.c)。
