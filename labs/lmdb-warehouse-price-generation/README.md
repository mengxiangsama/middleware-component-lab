# LMDB：原子切换仓库拣货端的本地价格版本

## 这个组件在项目中解决什么问题

仓库终端离线时仍需读最近一次完整的售后计价表。假设两件商品旧价分别是 1299 和 2099 分，新价分别是 1199 和 1899 分。若下载到第一件商品就覆盖当前价格，一张退货单可能读到一个新价、一个旧价。用 LMDB 把整份新价格和生效版本放进同一事务；同一笔读取也固定在一个快照。下载源与本地查询的分工是：上游提供完整版本，导入器校验后提交，查询端在一次读事务中先读版本再查商品。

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
