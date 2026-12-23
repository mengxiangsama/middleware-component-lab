# 改址成功后，发货详情从副本读到旧地址

**解决什么问题？** 用户把排队发货单从地址 A 改成 B，写请求已收到修订 2；下一次详情读到异步副本上的修订 1，又显示 A。副本接收了复制日志也不代表已经执行；只查复制进程在线不能保证这笔改址可见。

**怎么用？** 发货服务在主库提交后返回这张单的修订号，下次详情读携带最低可接受版本。只读副本查到同一张单且修订不低于要求才返回；否则在同一请求预算内到主库复核。如果主库也读不到所需版本，表示当前不能确认，不返回旧地址当作最终结果。必要时直接把改址后的首个读请求路由主库。

## 接入步骤与选择

1. **后端写入**：改址与同一发货单的递增版本在一个事务提交，提交后才返回版本。最低版本来自服务端可信且与订单/租户绑定的回执；它不是权限凭证。读路径仍按租户、用户和单号鉴权。不要直接拿客户端任意填的版本号触发长等待。
2. **后端读取**：普通详情可先查副本；最低版本不满足或新创建的记录尚查不到时，短时回主库（或返回待确认），匹配发货单 ID 的版本与地址必须来自同一读操作。不在旧长事务里复用先前查询结果。被删、作废或换身份的发货单需要单独裁决，不能比较另一张单的版本。
3. **可选地等待 GTID**：只有服务端可靠拿到本次提交的 GTID 时，才在目标副本内有界执行 `SELECT WAIT_FOR_EXECUTED_GTID_SET(?, ?)`。返回 0 只说明该节点执行过；用**同一节点上新的读视图**查询并验版本。超时（返回 1）、NULL 或异常不代表新值可用，按统一截止时间回主库或失败。本实验只在没有其他业务写入的隔离源使用全局 GTID 差集定位本次事务，生产并行写入不要把全局差集当作请求自己的 GTID。
4. **仓库真正交运前**：查询已冻结的发货快照及状态，以主库事务校验版本/占有权。此处的详情读保证不能替代[原发货快照](../../docs/scenarios/shipment-address-snapshot.md)或承运商建单前的操作确认。

主库直读最简单，增加主库读量；版本下限可复用副本并识别陈旧但需在读写接口传递版本；GTID 等待适用于明确连接和复制拓扑，会占连接及请求时间，且不消除旧的事务快照。仅截图、库存读缓存或延迟监控不能代替本次改址的提交记录。

## 运行

Linux x86_64 非 root、Python 3；仓库脚本准备 MySQL Community 8.0.46、PyMySQL 1.1.2，启动两个独立回环实例。测试地址仅为 A/B 标签。运行：

```sh
sh labs/mysql-shipment-replica/verify.sh
```

[建表、停复应用线程、GTID 与版本核对](run.py)。2026-12-24 北京时间 02:00，OpenAI 托管 Linux、Python 3.12.16，两台进程在同一主机。验证范围是单源副本及单表改址。本地复制使用独立测试账户和临时证书，未验生产身份验证、RDS 代理、故障切主/分库、多个副本、连接池路由、实际地址或承运商。

- [MySQL GTID 等待函数](https://dev.mysql.com/doc/refman/8.0/en/gtid-functions.html)
- [配置复制源](https://dev.mysql.com/doc/refman/8.0/en/change-replication-source-to.html)
- [停止复制线程](https://dev.mysql.com/doc/refman/8.0/en/stop-replica.html)
- [InnoDB 一致性读](https://dev.mysql.com/doc/refman/8.0/en/innodb-consistent-read.html)

### 实测输出

```text
I/O received rev=2; apply paused: GTID wait=1, replica=A/1, primary fallback=B/2
applier caught up: wait=0, existing RR read still A/1; fresh read=B/2
MySQL 8.0.46 primary/replica acceptance passed
```
