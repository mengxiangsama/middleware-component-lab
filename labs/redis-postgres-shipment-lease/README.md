# Redis Streams + PostgreSQL：接管发货任务后再确认

**解决什么问题？** 发货 Worker A 超时，B 接管；A 的旧回执不能覆盖 B。另一个窗口是 B 已把结果写入数据库，但在 Redis ACK 前退出，C 应确认这条消息而不是重复创建发货回执。

**怎么使用？** Redis Streams 只唤醒和交接消息，PostgreSQL 保存任务代数、租期和唯一业务回执。用消息里的稳定任务 ID 去数据库申请这条任务。仅数据库确认完成且唯一回执已提交后，才使用 Redis 当前消费者及该次投递次数 ACK。

## 接到哪一步

1. 业务库先存在任务，流消息携带该任务 ID。首次 XREADGROUP 或 XAUTOCLAIM 后记录实际消息 ID、消费者标识和这一次投递次数。生产给每次进程启动独立的消费者标识，不用 `JUSTID` 代替带内容及次数的接管。
2. 用消息 ID 对应的**业务任务 ID**定位 PostgreSQL 记录。Redis 接管可能早于数据库租期到期，此时新消费者拿不到数据库代数，不执行业务、不 ACK。后续须重试这个待确认项或由 DB 扫描恢复；不能只读 `>` 等新消息。
3. 回写用锁定的任务 ID 和领取时得到的代数，验证仍运行且未过期。此组合的时间由测试指定。若等锁可能跨过租期，参考[PostgreSQL 单库锁后重验](../postgres-shipment-lease-claim/README.md#pg-lease-wait)的 SQL 顺序。更新任务和插入由任务 ID 唯一约束的业务回执必须同一事务，不能直接调用会自行提交的单库函数。旧代得到零行，不写回执。示例中件数是本地合成结果；真实承运商调用要用自己可核验的幂等引用和查单，不能靠数据库回滚撤销外部请求。
4. 提交后用自动提交连接独立查询任务与对应代数的回执，再执行[原 Redis 归属检查脚本](../redis-stream-owner-ack-guard/ack.lua)。原 ACK 丢失时，新接管者看见匹配的已提交回执就只 ACK，不重跑业务。找不到回执不能用 Redis 有消息或 SQL 状态文字代替完成。
5. 两个组件没有跨库原子提交；恢复依赖稳定任务 ID、数据库可见结果与待确认项仍在。流消息被删除、裁剪或丢失时，需要数据库补扫/可靠投递，当前实验未覆盖。数据库读到的已完成回执在这一流程中不可再删除或变更代数。

## 运行与核对

Linux x86_64 非 root、C 编译器、make、Python 3（含 pip）、curl、tar（含 xz 支持）、unzip、sha256sum。脚本校验 Redis 官方源码和 Zonky 打包的 PostgreSQL 二进制发行包，独立构建 Redis、安装 psycopg，启动两个只监听回环的测试进程，退出清理实例及依赖产物。无需 Docker 或线上账号。

```sh
sh labs/redis-postgres-shipment-lease/verify.sh
```

| 受控输入 | 真实 Redis 与 PostgreSQL 的结果 |
| --- | --- |
| Redis 已把消息从 A 交给 B，但数据库时间距租期还差 1 秒 | B 拿不到新代数，业务不写、ACK=0，Pending owner 仍是 B、次数 2。数据库到期边界才从代数 1→2。 |
| A 迟到报 99 件，并尝试 ACK | 旧代更新 0，旧投递 ACK=0，无数据库回执。 |
| B 写 12 件后注入提交前回滚 | 独立连接看不到回执，也不 ACK；回滚后 Redis 待确认项仍在。 |
| B 真正提交 12 件，但实验刻意不发送 ACK | C 领取第 3 次投递；数据库无新代数可领，读到已提交回执后 ACK=1。旧 B 和重复 ACK 均为 0，两个不同消息 ID 的同任务最终仍只留一条回执。 |

2026-12-08：OpenAI 托管 Linux x86_64 / CPython 3.12.16 / PostgreSQL 17.8 + psycopg 3.3.2 / Redis 7.4.12。[脚本源码](run_lab.py)用真实单节点进程和独立连接。用可控业务时间与零空闲阈值验证交错，不把它当线上超时配置；提交后不 ACK 是确定性故障注入，不是进程掉电、网络断开、持久化重启或主从切换。无真实运单、跨库 XA 或生产投递保证。

[Redis XAUTOCLAIM](https://redis.io/docs/latest/commands/xautoclaim/) · [Redis XACK](https://redis.io/docs/latest/commands/xack/) · [PostgreSQL UPDATE 条件复查](https://www.postgresql.org/docs/17/transaction-iso.html#XACT-READ-COMMITTED) · [返回场景](../../docs/scenarios/shipment-task-lease-recovery.md)。
