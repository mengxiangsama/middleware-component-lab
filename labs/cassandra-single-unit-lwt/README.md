# Cassandra 轻量事务抢占最后一件库存

## 在项目中解决什么问题

仓库只剩一件商品，两个订单同时读到库存 `1`。如果两个请求读完后直接写 `0`，各自都可能认为自己预占成功。用 Cassandra 轻量事务（LWT）把“库存和版本仍是刚才读到的值”作为写入条件，在同一次操作中扣减库存、推进版本并记录获得预占的订单。

Cassandra 以 `(warehouse, sku)` 作为库存分区键，提供 `UPDATE ... IF` 条件写入。下单服务通过 Cassandra 驱动提交条件更新，检查 `[applied]` 后再继续订单流程。[CQL 条件更新](https://cassandra.apache.org/doc/5.0.9/cassandra/developing/cql/dml.html#update-statement) · [Cassandra 的单分区轻量事务](https://cassandra.apache.org/doc/5.0.9/cassandra/architecture/overview.html)

## 怎么使用

1. 为每个仓库的 SKU 保存 `available`、`stock_version` 和 `reserved_order`。应用按完整分区键读取，预占和补货都通过条件更新推进版本。[实验表与验证代码](verify.py)
2. 买家读到 `available=1`、`stock_version=1` 后执行以下更新，订单号和当前值在业务代码中用驱动参数绑定。只有 `[applied]=true` 的订单进入下一步，`false` 表示库存或版本已经改变。

   ```cql
   UPDATE lwt_lab.stock
   SET available = 0, stock_version = 2, reserved_order = 'order-a'
   WHERE warehouse = 'east' AND sku = 'sku-tripod'
   IF available = 1 AND stock_version = 1;
   ```

3. 补货也要验证原版本并写入新版本。库存恢复为 `1` 时，携带旧版本的请求仍不能占走新库存。实验对 Paxos 阶段用 `SERIAL`，提交和复读用 `QUORUM`。[Cassandra 一致性保证](https://cassandra.apache.org/doc/5.0.9/cassandra/architecture/guarantees.html) · [串行一致性](https://cassandra.apache.org/doc/5.0.9/cassandra/managing/tools/cqlsh.html#serial-consistency)

本例只更新一个 `(warehouse, sku)` 分区中的库存行。在多个商品、多个仓库或外部订单库之间协调预占，应用需要按业务维护各预占结果。单节点、复制因子为 1 的实验验证条件更新和读取，副本故障、跨数据中心一致性和并发性能需要对应规模的环境验证。

## 怎么运行和验证

需要 Docker 和 OpenSSL，从仓库根目录执行。

```sh
sh labs/cassandra-single-unit-lwt/verify.sh
```

脚本用锁定摘要的 Docker 官方 Cassandra 5.0.9 镜像启动单节点，关闭外部网络、不映射端口。`cqlsh` 查询 `system.local` 成功后才启动验证。两个买家使用容器内 `cqlsh` 自带的 Python 驱动建立独立连接，并等到双方都读出初始值后同时提交条件更新。脚本结束时移除容器和临时数据。[Apache Cassandra 5.0.9](https://cassandra.apache.org/_/download.html) · [Docker 官方 Cassandra 镜像](https://hub.docker.com/_/cassandra)

| 阶段 | 验证结果 |
| --- | --- |
| 两位买家读取库存 | 两边均看到库存 `1`、版本 `1`。 |
| 两位买家同条件预占 | 恰有一个 `[applied]=true`。失败方收到 `[applied]=false`、库存 `0`、版本 `2`。 |
| 普通 `QUORUM` 复读 | 库存仍为 `0`、版本为 `2`，`reserved_order` 为获胜订单。 |
| 补货后重试旧版本 | 补货成功，库存 `1`、版本 `3`。用旧版本 `1` 预占仍失败，库存继续为 `1`。 |

两位买家中的任意一位都可以先成功，实验比较存下的订单与真实响应中的获胜者。

2026-12-03 在 macOS 26.5 ARM64、Docker Engine 27.3.1 上，用 Cassandra 5.0.9 和镜像内置 Python 驱动 3.29.0 实测。一次运行中 `order-b` 获得预占，普通复读得到 `reserved_order=order-b`。补货后使用旧版本重试被拒绝，库存保持 `1`。
